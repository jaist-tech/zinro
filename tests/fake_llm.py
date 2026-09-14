"""テスト用の LLM。ネットワークも GPU も使わない。

* JSON を求められたら、スキーマの enum から**先頭以外**を含めて決定的に選ぶ
  （選択肢は毎回並べ替えられているので、先頭固定でも偏らない）。
* 台詞を求められたら、プロンプトから自分の名前と直前の話者を拾い、
  自然な日本語の 1 文を返す。役職を名乗る台詞にすると主張抽出が
  ``言及なし`` 以外を返すので、その経路も通る。

``script`` に ``(判定関数, 返り値)`` を並べると、特定のプロンプトに対する
応答を差し替えられる。
"""

from __future__ import annotations

import json
import random
import re
from typing import Any, Callable, Iterator

from zinro.config import Settings
from zinro.llm import BaseClient, LLMResult

Rule = tuple[Callable[[str, str], bool], Any]


class FakeClient(BaseClient):
    def __init__(self, settings: Settings | None = None, script: list[Rule] | None = None, seed: int = 0) -> None:
        super().__init__(settings or Settings(model="fake"))
        self.script = list(script or [])
        self.rng = random.Random(seed)
        self.calls: list[dict[str, Any]] = []

    # ---- 接続系は何もしない
    def preflight(self) -> None:
        return None

    def available_models(self) -> list[str]:
        return ["fake"]

    def _scripted(self, system: str, user: str) -> Any | None:
        for matches, value in self.script:
            if matches(system, user):
                return value(system, user) if callable(value) else value
        return None

    # ---- 台詞
    def _speech(self, system: str, user: str) -> str:
        me = re.search(r"あなたは「([^」]+)」", system)
        name = me.group(1) if me else "私"
        prior = re.search(r"直前に (\S+) があなたに話しかけている", user)
        role = re.search(r"【あなたのカード（配られたとき）】\n([^:：\n]+)", system)
        role_name = role.group(1).strip() if role else "村人"
        if prior:
            return f"{prior.group(1)}さん、聞いてくれてありがとう。私は{role_name}です。まだ誰が怪しいかは決めきれていないので、皆さんの話をもう少し聞かせてください。"
        return f"私は{role_name}です。夜に見たものは今は言いませんが、嘘をついている人がいれば必ず矛盾が出るはずです。皆さんの意見を聞きたいです。"

    def chat(self, system: str, user: str, *, temperature=None, num_predict=None, schema=None, seed_offset: int = 0) -> LLMResult:
        self.calls.append({"system": system, "user": user, "schema": schema})
        scripted = self._scripted(system, user)
        if schema is not None:
            payload = scripted if isinstance(scripted, dict) else self._fill(schema, system, user)
            text = json.dumps(payload, ensure_ascii=False)
        else:
            text = scripted if isinstance(scripted, str) else self._speech(system, user)
        result = LLMResult(text=text, elapsed=0.0)
        self.usage.record(result)
        return result

    def chat_stream(self, system: str, user: str, *, temperature=None, num_predict=None, seed_offset: int = 0) -> Iterator[str]:
        text = self.chat(system, user, seed_offset=seed_offset).text
        for i in range(0, len(text), 12):
            yield text[i : i + 12]

    # ---- JSON
    def _fill(self, schema: dict[str, Any], system: str, user: str) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for key, spec in schema.get("properties", {}).items():
            enum = spec.get("enum")
            if key == "role":
                # 台詞は「私は X です」と言っているので、その X を返す。
                m = re.search(r"私は([^\sです。]+)です", user.split("【発言】")[-1])
                payload[key] = m.group(1) if m and m.group(1) in enum else enum[-1]
            elif enum:
                payload[key] = enum[-1] if key in ("target", "target2", "seen") else self.rng.choice(enum)
            else:
                payload[key] = "テスト"
        return payload
