"""LLM クライアント。

対応するのは 2 つの方言。

* **ollama** — ローカルの ``/api/chat``。既定。
* **openai** — OpenAI 互換の ``/v1/chat/completions``。多くのホスティング
  事業者とゲートウェイがこの形を出しているので、1 つ実装すれば大抵繋がる。

共通の処理（利用統計・並列実行・JSON の取り出し）は ``BaseClient`` に置き、
方言ごとに違うところ（認証、ペイロードの組み方、応答とストリームの読み方）
だけを子クラスが持つ。

なぜ HTTP なのか（``ollama run`` を使わない理由）:
CLI は端末向けの出力器なので、パイプ越しでも 80 桁でハードラップし、
境界に ``\\x1b[5D\\x1b[K`` などのカーソル制御を **stdout に** 書き込む。
実測で同一プロンプトが CLI 74 秒 / HTTP 25 秒、かつ HTTP 側は無加工で使える。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Sequence, TypeVar

from .config import PROVIDER_CUSTOM, PROVIDER_OLLAMA, PROVIDER_OPENAI, Settings


class LLMError(RuntimeError):
    """モデルへの到達・応答に関する失敗。"""


class ModelMissingError(LLMError):
    """指定されたモデルが使えない。"""


class AuthError(LLMError):
    """認証に失敗した。再試行しても直らないので、代替手に落とさず対局を止める。"""


@dataclass(slots=True)
class LLMResult:
    text: str
    elapsed: float
    prompt_tokens: int = 0
    eval_tokens: int = 0


@dataclass(slots=True)
class Usage:
    """1 対局分の呼び出し統計。展示用のレイテンシ把握に使う。"""

    calls: int = 0
    failures: int = 0
    retries: int = 0
    #: LLM が使える台詞を返せず、決定から機械的に組み立てた回数。
    fallbacks: int = 0
    total_seconds: float = 0.0
    prompt_tokens: int = 0
    eval_tokens: int = 0
    per_call_seconds: list[float] = field(default_factory=list)
    #: 投票フェーズは並列に呼ぶので、集計は排他する。
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, result: LLMResult) -> None:
        with self._lock:
            self.calls += 1
            self.total_seconds += result.elapsed
            self.prompt_tokens += result.prompt_tokens
            self.eval_tokens += result.eval_tokens
            self.per_call_seconds.append(result.elapsed)

    @property
    def mean_seconds(self) -> float:
        return self.total_seconds / self.calls if self.calls else 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "failures": self.failures,
            "retries": self.retries,
            "fallbacks": self.fallbacks,
            "total_seconds": round(self.total_seconds, 1),
            "mean_seconds": round(self.mean_seconds, 1),
            "prompt_tokens": self.prompt_tokens,
            "eval_tokens": self.eval_tokens,
        }


#: 推論モデルは思考にも出力トークンを使う。予算を使い切ると本文が
#: 1 文字も返らないが、失敗の理由が分からないと黙って代替手に落ちる。
REASONING_ATE_BUDGET = (
    "本文が空でした。モデルが思考（reasoning）に出力予算を使い切っています。"
    "事業者側で推論を切るか、--extra で指定してください"
    "（ローカルの Ollama なら --provider ollama を使えば think=false が効きます）。"
)

T = TypeVar("T")


class BaseClient:
    """方言に依らない部分。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.usage = Usage()

    # -------------------------------------------------- 方言ごとに実装する
    def _endpoint(self, streaming: bool) -> str:
        raise NotImplementedError

    def _headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json"}

    def _body(
        self,
        system: str,
        user: str,
        *,
        temperature: float,
        num_predict: int,
        schema: dict[str, Any] | None,
        stream: bool,
        seed_offset: int,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _extract(self, payload: dict[str, Any]) -> tuple[str, int, int]:
        """完了応答から (本文, prompt トークン, 生成トークン) を取り出す。"""
        raise NotImplementedError

    def _stream_delta(
        self, line: str
    ) -> tuple[str | None, tuple[int, int] | None, bool]:
        """ストリームの 1 行から (差分, 終了時のトークン数, 推論が来たか) を返す。

        推論モデルは本文より先に思考を吐く。それを本文と取り違えないため、
        また「思考だけで出力予算を使い切った」を検出できるようにするため、
        推論が来たかどうかを別に返す。
        """
        raise NotImplementedError

    def available_models(self) -> list[str]:
        raise NotImplementedError

    # -------------------------------------------------- 共通
    def _messages(self, system: str, user: str) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _seed(self, offset: int) -> int | None:
        if self.settings.seed is None:
            return None
        # 同一プロンプトを再試行するとき同じ出力を引かないようずらす。
        return self.settings.seed + offset

    def _open(self, url: str, body: dict[str, Any] | None, method: str = "POST"):
        data = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if body is not None
            else None
        )
        request = urllib.request.Request(
            url, data=data, headers=self._headers(), method=method
        )
        try:
            return urllib.request.urlopen(request, timeout=self.settings.timeout)
        except urllib.error.HTTPError as exc:  # pragma: no cover - 環境依存
            detail = exc.read().decode("utf-8", "replace")[:400]
            if exc.code in (401, 403):
                raise AuthError(
                    f"認証に失敗しました（HTTP {exc.code}）。"
                    f"API キーを確認してください（環境変数 {self.settings.api_key_env}）。"
                ) from exc
            if exc.code == 404 or "model" in detail.lower():
                raise ModelMissingError(
                    f"モデル {self.settings.model!r} が使えません（HTTP {exc.code}）: {detail}"
                ) from exc
            raise LLMError(f"HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:  # pragma: no cover - 環境依存
            raise LLMError(
                f"{self.settings.base_url} に接続できません: {exc.reason}"
            ) from exc

    def chat(
        self,
        system: str,
        user: str,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        schema: dict[str, Any] | None = None,
        seed_offset: int = 0,
    ) -> LLMResult:
        body = self._body(
            system,
            user,
            temperature=self._temperature(temperature),
            num_predict=self._num_predict(num_predict),
            schema=schema,
            stream=False,
            seed_offset=seed_offset,
        )
        started = time.monotonic()
        with self._open(self._endpoint(False), body) as response:
            payload = json.loads(response.read())
        text, prompt_tokens, eval_tokens = self._extract(payload)
        result = LLMResult(
            text=text or "",
            elapsed=time.monotonic() - started,
            prompt_tokens=prompt_tokens,
            eval_tokens=eval_tokens,
        )
        self.usage.record(result)
        return result

    def chat_stream(
        self,
        system: str,
        user: str,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        seed_offset: int = 0,
    ) -> Iterator[str]:
        """トークンを逐次返す。UI の体感速度のために使う。"""
        body = self._body(
            system,
            user,
            temperature=self._temperature(temperature),
            num_predict=self._num_predict(num_predict),
            schema=None,
            stream=True,
            seed_offset=seed_offset,
        )
        started = time.monotonic()
        pieces: list[str] = []
        prompt_tokens = eval_tokens = 0
        reasoning_seen = False
        with self._open(self._endpoint(True), body) as response:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                delta, totals, reasoning = self._stream_delta(line)
                reasoning_seen = reasoning_seen or reasoning
                if delta:
                    pieces.append(delta)
                    yield delta
                if totals is not None:
                    prompt_tokens, eval_tokens = totals
        if not pieces and reasoning_seen:
            raise LLMError(REASONING_ATE_BUDGET)
        self.usage.record(
            LLMResult(
                text="".join(pieces),
                elapsed=time.monotonic() - started,
                prompt_tokens=prompt_tokens,
                eval_tokens=eval_tokens,
            )
        )

    def chat_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        *,
        seed_offset: int = 0,
    ) -> dict[str, Any]:
        """スキーマ強制で JSON を得る。ルール検証は呼び出し側が行う。"""
        result = self.chat(
            system,
            user,
            temperature=self.settings.temperature_decide,
            num_predict=self.settings.num_predict_decide,
            schema=schema,
            seed_offset=seed_offset,
        )
        text = result.text.strip()
        if not text:
            raise LLMError("空の応答")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            # スキーマ指定があれば通常は起きないが、最初の JSON を拾い直す。
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                raise LLMError(f"JSON として解釈できません: {text[:200]!r}") from exc
            parsed = json.loads(text[start : end + 1])
        if not isinstance(parsed, dict):
            raise LLMError(f"JSON オブジェクトではありません: {text[:200]!r}")
        return parsed

    def map_parallel(
        self, tasks: Sequence[Callable[[], T]], max_workers: int | None = None
    ) -> list[T]:
        """独立した呼び出しを並列化する（投票フェーズなど）。"""
        if not tasks:
            return []
        if len(tasks) == 1:
            return [tasks[0]()]
        with ThreadPoolExecutor(max_workers=max_workers or len(tasks)) as pool:
            return list(pool.map(lambda fn: fn(), tasks))

    def preflight(self) -> None:
        """対局開始前に到達性とモデルの存在を確かめる。"""
        models = self.available_models()
        if models and self.settings.model not in models:
            base = self.settings.model.split(":")[0]
            if not any(m.split(":")[0] == base for m in models):
                raise ModelMissingError(
                    f"モデル {self.settings.model!r} が見つかりません。"
                    f"\n利用可能: {', '.join(models[:20]) or '(なし)'}"
                )

    # -------------------------------------------------- 既定値
    def _temperature(self, value: float | None) -> float:
        return value if value is not None else self.settings.temperature_speak

    def _num_predict(self, value: int | None) -> int:
        return value if value is not None else self.settings.num_predict_speak


class OllamaClient(BaseClient):
    """ローカル Ollama の ``/api/chat``。"""

    def _endpoint(self, streaming: bool) -> str:
        return f"{self.settings.base_url.rstrip('/')}/api/chat"

    def _body(self, system, user, *, temperature, num_predict, schema, stream, seed_offset):
        options: dict[str, Any] = {
            "temperature": temperature,
            "num_predict": num_predict,
            "num_ctx": self.settings.num_ctx,
        }
        seed = self._seed(seed_offset)
        if seed is not None:
            options["seed"] = seed
        body: dict[str, Any] = {
            "model": self.settings.model,
            "messages": self._messages(system, user),
            "stream": stream,
            "think": self.settings.think,
            "keep_alive": self.settings.keep_alive,
            "options": options,
        }
        if schema is not None:
            body["format"] = schema
        body.update(self.settings.extra_body)
        return body

    def _extract(self, payload):
        return (
            (payload.get("message") or {}).get("content", ""),
            payload.get("prompt_eval_count", 0) or 0,
            payload.get("eval_count", 0) or 0,
        )

    def _stream_delta(self, line):
        chunk = json.loads(line)
        message = chunk.get("message") or {}
        totals = None
        if chunk.get("done"):
            totals = (
                chunk.get("prompt_eval_count", 0) or 0,
                chunk.get("eval_count", 0) or 0,
            )
        return message.get("content", ""), totals, bool(message.get("thinking"))

    def available_models(self) -> list[str]:
        url = f"{self.settings.base_url.rstrip('/')}/api/tags"
        with self._open(url, None, method="GET") as response:
            body = json.loads(response.read())
        return [m["name"] for m in body.get("models", [])]


class OpenAIClient(BaseClient):
    """OpenAI 互換の ``/v1/chat/completions``。

    ``base_url`` には ``/v1`` まで含めた URL を渡す
    （例: ``https://api.example.com/v1``）。
    """

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        # キーは設定に直接あればそれ、なければ環境変数から。ファイルや引数には置かない。
        if not self.settings.api_key:
            self.settings.api_key = api_key_from_env(self.settings.api_key_env)
        #: json_schema を受け付けない実装があるので、拒否されたら
        #: json_object に落として以後それを使う。
        self._schema_supported = True
        #: 相手が「知らない」と拒否したフィールド。Gemini の互換 API は ``seed`` を
        #: 受け付けない（HTTP 400 Unknown name "seed"）。一度拒否されたら以後は送らない。
        self._unsupported: set[str] = set()

    _UNKNOWN_FIELD = re.compile(r'Unknown name \\?"(\w+)\\?"')

    def _drop_unknown_field(self, exc: LLMError) -> bool:
        match = self._UNKNOWN_FIELD.search(str(exc))
        if match and match.group(1) not in self._unsupported:
            self._unsupported.add(match.group(1))
            return True
        return False

    def chat(self, system, user, **kw):
        try:
            return super().chat(system, user, **kw)
        except LLMError as exc:
            if not self._drop_unknown_field(exc):
                raise
            return super().chat(system, user, **kw)

    def chat_stream(self, system, user, **kw):
        try:
            yield from super().chat_stream(system, user, **kw)
        except LLMError as exc:
            # 相手が知らないフィールドを拒否した場合だけ、それを落として一度やり直す。
            if not self._drop_unknown_field(exc):
                raise
            yield from super().chat_stream(system, user, **kw)

    def _endpoint(self, streaming: bool) -> str:
        return f"{self.settings.base_url.rstrip('/')}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        return headers

    def _body(self, system, user, *, temperature, num_predict, schema, stream, seed_offset):
        body: dict[str, Any] = {
            "model": self.settings.model,
            "messages": self._messages(system, user),
            "stream": stream,
            "temperature": temperature,
            "max_tokens": num_predict,
        }
        seed = self._seed(seed_offset)
        if seed is not None:
            body["seed"] = seed
        if stream:
            body["stream_options"] = {"include_usage": True}
        if schema is not None:
            body["response_format"] = self._response_format(schema)
        if not self.settings.think:
            # vLLM 系の思考モデル（Qwen3 / Nemotron など）は chat template の引数で
            # 思考を切る。知らない相手は 400 で拒否するので、その場合は落として送り直す。
            body["chat_template_kwargs"] = {"enable_thinking": False}
        # 事業者ごとの指定をそのまま通す（上の既定値を上書きできる）。
        body.update(self.settings.extra_body)
        for field_name in self._unsupported:
            body.pop(field_name, None)
        return body

    def _response_format(self, schema: dict[str, Any]) -> dict[str, Any]:
        if not self._schema_supported:
            return {"type": "json_object"}
        strict = dict(schema)
        # strict モードは追加プロパティの禁止を要求する。
        strict.setdefault("additionalProperties", False)
        return {
            "type": "json_schema",
            "json_schema": {"name": "decision", "strict": True, "schema": strict},
        }

    def chat_json(self, system, user, schema, *, seed_offset=0):
        try:
            return super().chat_json(system, user, schema, seed_offset=seed_offset)
        except LLMError as exc:
            if not self._schema_supported or "json_schema" not in str(exc):
                raise
            # スキーマ強制に対応していない相手だった。以後 json_object を使う。
            self._schema_supported = False
            hint = (
                f"{user}\n\n次の JSON Schema に厳密に従って、"
                f"JSON オブジェクトだけを出力してください:\n"
                f"{json.dumps(schema, ensure_ascii=False)}"
            )
            return super().chat_json(system, hint, schema, seed_offset=seed_offset)

    def _extract(self, payload):
        choices = payload.get("choices") or [{}]
        usage = payload.get("usage") or {}
        message = choices[0].get("message") or {}
        content = message.get("content", "")
        if not content and (
            message.get("reasoning") or message.get("reasoning_content")
        ):
            raise LLMError(REASONING_ATE_BUDGET)
        return (
            content,
            usage.get("prompt_tokens", 0) or 0,
            usage.get("completion_tokens", 0) or 0,
        )

    def _stream_delta(self, line):
        if not line.startswith("data:"):
            return None, None, False
        data = line[5:].strip()
        if data == "[DONE]":
            return None, None, False
        chunk = json.loads(data)
        choices = chunk.get("choices") or []
        delta = (choices[0].get("delta") or {}) if choices else {}
        usage = chunk.get("usage")
        totals = (
            (usage.get("prompt_tokens", 0) or 0, usage.get("completion_tokens", 0) or 0)
            if usage
            else None
        )
        # 事業者によって reasoning / reasoning_content と名前が違う。
        reasoning = bool(delta.get("reasoning") or delta.get("reasoning_content"))
        return delta.get("content", ""), totals, reasoning

    def available_models(self) -> list[str]:
        """一覧を出さない実装もあるので、取れなければ空で返す。"""
        try:
            url = f"{self.settings.base_url.rstrip('/')}/models"
            with self._open(url, None, method="GET") as response:
                body = json.loads(response.read())
        except AuthError:
            raise
        except LLMError:
            return []
        # Gemini の互換 API は "models/gemini-..." の形で返す。指定は接頭辞なしで通るので揃える。
        return [str(m["id"]).removeprefix("models/") for m in body.get("data", [])]


CLIENTS: dict[str, type[BaseClient]] = {
    PROVIDER_OLLAMA: OllamaClient,
    PROVIDER_CUSTOM: OpenAIClient,
    PROVIDER_OPENAI: OpenAIClient,
}


def make_client(settings: Settings) -> BaseClient:
    try:
        return CLIENTS[settings.provider](settings)
    except KeyError:
        raise LLMError(
            f"未知のプロバイダ {settings.provider!r}。"
            f"使えるのは: {', '.join(CLIENTS)}"
        ) from None


def api_key_from_env(name: str) -> str | None:
    return os.environ.get(name) or None
