"""NPC。

人間と同じ順序で振る舞う: まず口を開き、言ったことが記録される。
発言から主張を抜き出す工程は人間の発言と共通で（``extract_claim``）、
NPC の場合だけ、抜き出した主張がルールに反していれば言い直させる。

投票と夜の選択は JSON Schema で選択肢を強制し、外れたら最後は乱数ではなく
選択肢の先頭に落とす（選択肢は毎回並べ替えてあるので、実質的に無作為）。
"""

from __future__ import annotations

import random
from typing import Callable, Generator

from .. import guard
from ..config import Settings
from ..llm import AuthError, BaseClient, LLMError
from . import prompts
from .ruleset import Ruleset, Step
from .table import NONE, SILENT, Claim, PlayerName, Table

DebugSink = Callable[[str, str], None]


class Npc:
    def __init__(
        self,
        client: BaseClient,
        settings: Settings,
        rules: Ruleset,
        rng: random.Random,
        debug: DebugSink | None = None,
    ) -> None:
        self.client = client
        self.settings = settings
        self.rules = rules
        self.rng = rng
        self._debug = debug
        #: 直近の LLM エラー。全滅したときにエンジンが理由を示すために持つ。
        self.last_error: str | None = None

    def _log(self, label: str, text: str) -> None:
        if self._debug is not None:
            self._debug(label, text)

    def _system(self, table: Table, name: PlayerName) -> str:
        return prompts.system_prompt(table, self.rules, name, self.settings.language)

    # ---------------------------------------------------------------- 発言
    def speak_iter(
        self,
        table: Table,
        name: PlayerName,
        *,
        stream: bool = True,
    ) -> Generator[str, None, tuple[str, Claim | None]]:
        """トークンを ``yield`` し、確定した (発言, 主張) を ``return`` する。

        主張がルールに反していれば理由を添えて言い直させる。
        言い直しはストリームしない（途中経過が二重に見えるため）。
        """
        system = self._system(table, name)
        secrets = [f.text for f in table.facts[name]]
        note: str | None = None
        last_text = ""

        for attempt in range(self.settings.speak_retries + 1):
            user = prompts.speak_prompt(
                table,
                self.rules,
                name,
                min_chars=self.settings.say_min_chars,
                max_chars=self.settings.say_max_chars,
                retry_note=note,
                language=self.settings.language,
            )
            self._log(f"speak/{name}/{attempt}", user)
            try:
                if stream and attempt == 0:
                    pieces: list[str] = []
                    for delta in self.client.chat_stream(system, user, seed_offset=attempt * 37):
                        pieces.append(delta)
                        yield delta
                    raw = "".join(pieces)
                else:
                    raw = self.client.chat(system, user, seed_offset=attempt * 37).text
            except AuthError:
                raise
            except LLMError as exc:
                self.client.usage.failures += 1
                self.last_error = str(exc)
                note = f"応答が得られませんでした（{exc}）"
                continue

            text = guard.polish(raw, name, max_chars=self.settings.say_max_chars)
            problem = guard.inspect(text, secrets=secrets, min_chars=self.settings.say_min_chars // 3, language=self.settings.language)
            if problem is not None:
                self.client.usage.retries += 1
                self._log(f"speak/{name}/rejected", f"{problem} | {text[:120]!r}")
                note = problem
                continue

            claim = self.extract_claim(table, name, text)
            reasons = self.rules.check_claim(table, name, claim) if claim is not None else []
            if not reasons:
                return text, claim
            self.client.usage.retries += 1
            self._log(f"speak/{name}/claim-rejected", " / ".join(reasons))
            note = "\n".join(f"- {r}" for r in reasons)
            last_text = text

        # 何度言い直しても主張がルールに合わない。発言は残し、主張としては記録しない。
        self.client.usage.fallbacks += 1
        if last_text:
            return last_text, None
        return self._compose_fallback(table, name), None

    def _compose_fallback(self, table: Table, name: PlayerName) -> str:
        """LLM が使える台詞を返せなかったときの、最低限の一言。"""
        if self.settings.language == "zh":
            return "我暂时没有更多线索，想先听听大家的看法。"
        if self.settings.language == "en":
            return "I have no more information to share yet. I would like to hear what everyone else thinks."
        last = table.last_utterance()
        if last is not None and name in last.addressed:
            return f"{last.speaker}さん、その点については今は何も言えません。他の方の話を聞かせてください。"
        return "私からは今のところ言えることがありません。皆さんの話を聞かせてください。"

    def speak(self, table: Table, name: PlayerName) -> tuple[str, Claim | None]:
        generator = self.speak_iter(table, name, stream=False)
        while True:
            try:
                next(generator)
            except StopIteration as stop:
                return stop.value

    # ---------------------------------------------------------------- 主張の抽出
    def extract_claim(self, table: Table, speaker: PlayerName, text: str) -> Claim | None:
        """発言から話者自身についての主張を抜き出す。役職に触れていなければ None。"""
        schema = prompts.extract_schema(table, self.rules, speaker)
        user = prompts.extract_prompt(table, self.rules, speaker, text)
        try:
            payload = self.client.chat_json(prompts.EXTRACT_SYSTEM, user, schema)
        except AuthError:
            raise
        except LLMError as exc:
            self.client.usage.failures += 1
            self.last_error = str(exc)
            return None
        role = str(payload.get("role") or prompts.NO_MENTION).strip()
        if role == prompts.NO_MENTION:
            return None
        claim = Claim(
            role=role,
            target=str(payload.get("target") or NONE).strip(),
            target2=str(payload.get("target2") or NONE).strip(),
            seen=str(payload.get("seen") or NONE).strip(),
        )
        # 「私は怪盗です」と役職だけを言い直したなら、前に述べた中身を引き継ぐ。
        # 中身が空になったことを「報告を変えた」と扱わないため。
        prior = table.current_claim(speaker)
        if prior is not None and prior.role == claim.role and (claim.target, claim.target2, claim.seen) == (NONE, NONE, NONE):
            return prior
        return self.rules.normalize_claim(table, speaker, claim)

    # ---------------------------------------------------------------- 選択
    def _pick(self, system: str, user: str, options: list[str], key: str) -> str:
        schema = prompts.choice_schema(options, key)
        for attempt in range(self.settings.json_retries + 1):
            try:
                payload = self.client.chat_json(system, user, schema, seed_offset=attempt * 101)
            except AuthError:
                raise
            except LLMError as exc:
                self.client.usage.failures += 1
                self.last_error = str(exc)
                continue
            choice = str(payload.get(key, "")).strip()
            if choice in options:
                return choice
            self.client.usage.retries += 1
        self.client.usage.fallbacks += 1
        return options[0]

    def vote(self, table: Table, name: PlayerName, options: list[str], *, runoff: bool) -> str:
        user = prompts.vote_prompt(table, self.rules, name, options, self.rng, runoff=runoff)
        self._log(f"vote/{name}", user)
        return self._pick(self._system(table, name), user, options, "vote")

    def choose(self, table: Table, step: Step) -> str:
        assert step.actor is not None and step.options
        user = prompts.choice_prompt(table, self.rules, step, self.rng)
        self._log(f"step/{step.id}/{step.actor}", user)
        return self._pick(self._system(table, step.actor), user, list(step.options), "choice")
