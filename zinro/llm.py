"""Ollama HTTP クライアント。

旧実装は ``subprocess.run(["ollama", "run", MODEL], ...)`` で CLI を叩いていた。
CLI は端末向けの出力器なので、パイプ越しでも

* 80 桁でハードラップし、境界に ``\\x1b[5D\\x1b[K`` などのカーソル制御を **stdout に**
  書き込む（日本語の文中に混入し、単語が二重化する）
* 思考モデルでは ``Thinking...`` 〜 ``...done thinking.`` を本文と混ぜて出す

という挙動になる。実測では同一プロンプトで CLI 74 秒 / HTTP 25 秒、
かつ HTTP 側の出力は完全に無加工で使える。

HTTP に移すことで追加で得られるもの:

* ``format`` に JSON Schema を渡せる → 決定を正規表現で推測しなくてよい
* ``system`` と ``user`` を分離できる → 戦略文の復唱が激減する
* ``seed`` を固定できる → テストと評測が再現可能になる
* ``keep_alive`` でモデルを常駐させられる
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Sequence, TypeVar

from .config import Settings


class OllamaError(RuntimeError):
    """Ollama への到達・応答に関する失敗。"""


class ModelMissingError(OllamaError):
    """モデルが pull されていない。"""


@dataclass(slots=True)
class LLMResult:
    text: str
    elapsed: float
    prompt_tokens: int = 0
    eval_tokens: int = 0

    @property
    def tokens_per_second(self) -> float:
        return self.eval_tokens / self.elapsed if self.elapsed > 0 else 0.0


@dataclass(slots=True)
class Usage:
    """1 対局分の呼び出し統計。展会用のレイテンシ把握に使う。"""

    calls: int = 0
    failures: int = 0
    retries: int = 0
    total_seconds: float = 0.0
    prompt_tokens: int = 0
    eval_tokens: int = 0
    per_call_seconds: list[float] = field(default_factory=list)
    #: 投票フェーズは並列に呼ぶので、集計は排他する。
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, result: LLMResult) -> None:
        with self._lock:
            self._record(result)

    def _record(self, result: LLMResult) -> None:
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
            "total_seconds": round(self.total_seconds, 1),
            "mean_seconds": round(self.mean_seconds, 1),
            "prompt_tokens": self.prompt_tokens,
            "eval_tokens": self.eval_tokens,
        }


T = TypeVar("T")


class OllamaClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.usage = Usage()

    # ------------------------------------------------------------ 低レベル
    def _post(self, path: str, payload: dict[str, Any], stream: bool = False):
        url = f"{self.settings.host.rstrip('/')}{path}"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            return urllib.request.urlopen(request, timeout=self.settings.timeout)
        except urllib.error.HTTPError as exc:  # pragma: no cover - 環境依存
            body = exc.read().decode("utf-8", "replace")
            if "not found" in body and "model" in body:
                raise ModelMissingError(
                    f"モデル {self.settings.model!r} が見つかりません。"
                    f"`ollama pull {self.settings.model}` を実行してください。"
                ) from exc
            raise OllamaError(f"Ollama HTTP {exc.code}: {body[:400]}") from exc
        except urllib.error.URLError as exc:  # pragma: no cover - 環境依存
            raise OllamaError(
                f"Ollama ({self.settings.host}) に接続できません: {exc.reason}。"
                "`ollama serve` が動作しているか確認してください。"
            ) from exc

    def _options(self, temperature: float, num_predict: int) -> dict[str, Any]:
        options: dict[str, Any] = {
            "temperature": temperature,
            "num_predict": num_predict,
            "num_ctx": self.settings.num_ctx,
        }
        if self.settings.seed is not None:
            options["seed"] = self.settings.seed
        return options

    def _payload(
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
        options = self._options(temperature, num_predict)
        if "seed" in options:
            # 同一プロンプトを再試行するとき同じ出力を引かないよう、呼び出しごとにずらす。
            options["seed"] += seed_offset
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": stream,
            "think": self.settings.think,
            "keep_alive": self.settings.keep_alive,
            "options": options,
        }
        if schema is not None:
            payload["format"] = schema
        return payload

    # ------------------------------------------------------------ 公開 API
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
        payload = self._payload(
            system,
            user,
            temperature=(
                temperature
                if temperature is not None
                else self.settings.temperature_speak
            ),
            num_predict=(
                num_predict
                if num_predict is not None
                else self.settings.num_predict_speak
            ),
            schema=schema,
            stream=False,
            seed_offset=seed_offset,
        )
        started = time.monotonic()
        with self._post("/api/chat", payload) as response:
            body = json.loads(response.read())
        result = LLMResult(
            text=(body.get("message") or {}).get("content", "") or "",
            elapsed=time.monotonic() - started,
            prompt_tokens=body.get("prompt_eval_count", 0) or 0,
            eval_tokens=body.get("eval_count", 0) or 0,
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
        payload = self._payload(
            system,
            user,
            temperature=(
                temperature
                if temperature is not None
                else self.settings.temperature_speak
            ),
            num_predict=(
                num_predict
                if num_predict is not None
                else self.settings.num_predict_speak
            ),
            schema=None,
            stream=True,
            seed_offset=seed_offset,
        )
        started = time.monotonic()
        pieces: list[str] = []
        prompt_tokens = eval_tokens = 0
        with self._post("/api/chat", payload, stream=True) as response:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                chunk = json.loads(line)
                delta = (chunk.get("message") or {}).get("content", "")
                if delta:
                    pieces.append(delta)
                    yield delta
                if chunk.get("done"):
                    prompt_tokens = chunk.get("prompt_eval_count", 0) or 0
                    eval_tokens = chunk.get("eval_count", 0) or 0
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
        """スキーマ強制で JSON を得る。パースは呼び出し側で検証する。"""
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
            raise OllamaError("空の応答")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            # format 指定があれば通常起きないが、念のため最初の JSON オブジェクトを拾う。
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                raise OllamaError(f"JSON として解釈できません: {text[:200]!r}") from exc
            parsed = json.loads(text[start : end + 1])
        if not isinstance(parsed, dict):
            raise OllamaError(f"JSON オブジェクトではありません: {text[:200]!r}")
        return parsed

    # ------------------------------------------------------------ 並列実行
    def map_parallel(
        self, tasks: Sequence[Callable[[], T]], max_workers: int | None = None
    ) -> list[T]:
        """独立した呼び出しを並列化する（投票フェーズなど）。

        4 人の投票は互いに影響しないため、逐次だと 4 倍の待ち時間を払うだけ損。
        """
        if not tasks:
            return []
        if len(tasks) == 1:
            return [tasks[0]()]
        workers = max_workers or len(tasks)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(lambda fn: fn(), tasks))

    # ------------------------------------------------------------ 事前確認
    def available_models(self) -> list[str]:
        url = f"{self.settings.host.rstrip('/')}/api/tags"
        try:
            with urllib.request.urlopen(url, timeout=15) as response:
                body = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError) as exc:
            raise OllamaError(
                f"Ollama ({self.settings.host}) に接続できません: {exc}"
            ) from exc
        return [m["name"] for m in body.get("models", [])]

    def preflight(self) -> None:
        """対局開始前にモデルの存在を確認し、常駐させておく。"""
        models = self.available_models()
        if self.settings.model not in models:
            base = self.settings.model.split(":")[0]
            if not any(m.split(":")[0] == base for m in models):
                raise ModelMissingError(
                    f"モデル {self.settings.model!r} は未取得です。"
                    f"`ollama pull {self.settings.model}` を実行してください。"
                    f"\n利用可能: {', '.join(models) or '(なし)'}"
                )
