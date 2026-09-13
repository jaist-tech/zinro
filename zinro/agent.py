"""NPC の思考。

**二段構成**にするのが本改修の核心。

1. ``decide`` — JSON Schema を強制して「CO・占い報告・投票先」を得る。
   Python がルール適合性を検証し、違反なら理由を返して 1〜2 回だけ書き直させ、
   それでも駄目なら決定論的な合法手に落とす。
2. ``speak`` — **確定済みの決定**を日本語の台詞に言い換えるだけ。

こうすると日本語の生成品質が勝敗に影響しなくなる。旧実装では
``<say>`` タグを正規表現で拾い、投票先も日本語から推測していたため、
モデルが思考中にタグ形式を復唱しただけで発言が「...」になり、
投票は乱数に落ちていた。
"""

from __future__ import annotations

import random
from typing import Callable, Generator

from . import guard
from .config import Settings
from .decision import (
    Decision,
    DecisionRejected,
    co_choices,
    decision_schema,
    fallback_decision,
    parse_decision,
    target_schema,
    vote_schema,
)
from .llm import BaseClient, LLMError
from .prompts import (
    answer_prompt,
    decide_prompt,
    revote_prompt,
    speak_prompt,
    system_prompt,
    target_prompt,
)
from .roles import Role
from .state import SILENT, SKIP, GameState, PlayerId
from .strategy import StrategyIndex

DebugSink = Callable[[str, str], None]


class Npc:
    """1 体の NPC の意思決定と発話。状態は持たず ``GameState`` を参照する。"""

    def __init__(
        self,
        client: BaseClient,
        settings: Settings,
        index: StrategyIndex,
        rng: random.Random,
        debug: DebugSink | None = None,
    ) -> None:
        self.client = client
        self.settings = settings
        self.index = index
        self.rng = rng
        self._debug = debug

    # ------------------------------------------------------------ 補助
    def _guide(self, state: GameState, player: PlayerId):
        return self.index.guide(state.selected_roles, state.roles[player])

    def _system(self, state: GameState, player: PlayerId) -> str:
        return system_prompt(state, player, self._guide(state, player))

    def _log(self, label: str, text: str) -> None:
        if self._debug is not None:
            self._debug(label, text)

    # ------------------------------------------------------------ 第 1 段: 決定
    def decide(self, state: GameState, player: PlayerId, round_no: int) -> Decision:
        system = self._system(state, player)
        schema = decision_schema(state, player)
        choices = co_choices(state)
        base = decide_prompt(
            state, player, round_no, self.settings.say_rounds, choices
        )
        notes: list[str] = []

        for attempt in range(self.settings.decide_retries + 1):
            user = base
            if notes:
                user += "\n\n【前回の回答が却下された理由】\n" + "\n".join(
                    f"- {n}" for n in notes
                ) + "\nこれを踏まえて答え直してください。"
            self._log(f"decide/{player}/attempt{attempt}", user)
            try:
                payload = self.client.chat_json(
                    system, user, schema, seed_offset=attempt * 101 + round_no
                )
            except LLMError as exc:
                self.client.usage.failures += 1
                notes = [f"応答が不正でした（{exc}）"]
                continue
            self._log(f"decide/{player}/raw", repr(payload))
            try:
                return parse_decision(payload, state, player)
            except DecisionRejected as exc:
                self.client.usage.retries += 1
                notes = exc.reasons

        # ここに来たら LLM は合法な決定を返せなかった。乱数ではなく方針で埋める。
        self._log(f"decide/{player}/fallback", "; ".join(notes))
        return fallback_decision(state, player, self.rng)

    # ------------------------------------------------------------ 第 2 段: 発話
    def speak(
        self,
        state: GameState,
        player: PlayerId,
        decision: Decision,
    ) -> str:
        """非ストリームで台詞を得る（CLI 用）。"""
        generator = self.speak_iter(state, player, decision, stream=False)
        while True:
            try:
                next(generator)
            except StopIteration as stop:
                return stop.value

    def speak_iter(
        self,
        state: GameState,
        player: PlayerId,
        decision: Decision,
        *,
        stream: bool = True,
    ) -> Generator[str, None, str]:
        """トークンを ``yield`` しながら台詞を生成し、確定テキストを ``return`` する。

        UI は途中経過を表示でき、確定テキストは検査を通ったものだけになる。
        """
        system = self._system(state, player)
        guide = self._guide(state, player)
        secrets = state.secret_lines(player)
        note: str | None = None

        for attempt in range(self.settings.speak_retries + 1):
            user = speak_prompt(
                state,
                player,
                decision_line=_decision_brief(decision),
                reason=decision.reason,
                guide=guide,
                min_chars=self.settings.say_min_chars,
                max_chars=self.settings.say_max_chars,
                retry_note=note,
            )
            self._log(f"speak/{player}/attempt{attempt}", user)
            try:
                if stream and attempt == 0:
                    pieces: list[str] = []
                    for delta in self.client.chat_stream(
                        system, user, seed_offset=attempt * 37
                    ):
                        pieces.append(delta)
                        yield delta
                    raw = "".join(pieces)
                else:
                    raw = self.client.chat(
                        system, user, seed_offset=attempt * 37
                    ).text
            except LLMError as exc:
                self.client.usage.failures += 1
                note = f"応答が得られませんでした（{exc}）"
                continue

            text = guard.polish(raw, player, max_chars=self.settings.say_max_chars)
            problem = guard.inspect(
                text, secrets=secrets, min_chars=self.settings.say_min_chars // 3
            )
            if problem is None:
                return text
            self.client.usage.retries += 1
            self._log(f"speak/{player}/rejected", f"{problem} | {text[:120]!r}")
            note = problem

        # 決定は確定しているので、そこから台詞を組み立てる。
        # 旧実装の代替値 "様子を見ています。" はプロンプトが禁じている表現だった。
        #
        # ここに落ちたことは表に出す。実際、OpenAI 互換の推論モデルで
        # 本文が常に空になり、1 局まるごと定型文で進んだのにログを
        # 読むまで気づけなかった。
        self.client.usage.fallbacks += 1
        self._log(f"speak/{player}/fallback", note or "理由不明")
        return compose_utterance(decision, player)

    # ------------------------------------------------------------ 投票・指名
    def revote(
        self, state: GameState, player: PlayerId, options: list[str], note: str
    ) -> str:
        system = self._system(state, player)
        schema = vote_schema(state, player, options)
        user = revote_prompt(state, player, options, note)
        try:
            payload = self.client.chat_json(system, user, schema)
            choice = str(payload.get("vote", "")).strip()
            if choice in options:
                return choice
        except LLMError:
            self.client.usage.failures += 1
        return self.rng.choice(options)

    def choose_target(
        self, state: GameState, player: PlayerId, options: list[str], task: str
    ) -> str:
        system = self._system(state, player)
        schema = target_schema(options)
        user = target_prompt(state, player, options, task)
        try:
            payload = self.client.chat_json(system, user, schema)
            choice = str(payload.get("target", "")).strip()
            if choice in options:
                return choice
        except LLMError:
            self.client.usage.failures += 1
        return self.rng.choice(options)

    # ------------------------------------------------------------ 質問への回答
    def answer(
        self, state: GameState, player: PlayerId, question: str, asker: PlayerId
    ) -> str:
        """質問フェーズの回答。

        旧実装は ``extract_tagged(raw, "answer")`` を使い、清洗が
        ``if tag == "say":`` の内側にあったため回答は無検査で表示されていた。
        実測で秘密情報がそのまま出力されるのを確認している。ここでは
        発言と同じ検査を通す。
        """
        system = self._system(state, player)
        secrets = state.secret_lines(player)
        note: str | None = None

        for attempt in range(self.settings.speak_retries + 1):
            user = answer_prompt(
                state,
                player,
                question,
                asker,
                min_chars=self.settings.say_min_chars,
                max_chars=self.settings.say_max_chars,
                retry_note=note,
            )
            try:
                raw = self.client.chat(system, user, seed_offset=attempt * 53).text
            except LLMError as exc:
                self.client.usage.failures += 1
                note = f"応答が得られませんでした（{exc}）"
                continue
            text = guard.polish(raw, player, max_chars=self.settings.say_max_chars)
            problem = guard.inspect(text, secrets=secrets, min_chars=8)
            if problem is None:
                return text
            self.client.usage.retries += 1
            note = problem

        commitment = state.commitments[player]
        stance = _spoken(commitment.co) if commitment.co else SILENT
        return f"私は{stance}です。それ以上は言えませんが、私を疑うのは筋が違うと思います。"


# ---------------------------------------------------------------- 台詞の組み立て
def _decision_brief(decision: Decision) -> str:
    lines = [f"- 名乗る役職: {decision.co}"]
    if decision.claim:
        lines.append(
            f"- 占い報告: {decision.claim.target} は {decision.claim.result}"
        )
    lines.append(f"- 最も疑っている相手: {decision.suspect}")
    lines.append(
        "- 投票先: 処刑なし（SKIP）"
        if decision.vote == SKIP
        else f"- 投票先: {decision.vote}"
    )
    return "\n".join(lines)


def _spoken(co: str) -> str:
    """CO 名を台詞向けの呼称に直す。"""
    try:
        return Role.parse(co).spoken
    except ValueError:
        return co


def compose_utterance(decision: Decision, player: PlayerId) -> str:
    """決定から、ルールに適合し戦略に沿った台詞を機械的に作る。

    LLM が使える台詞を返せなかった場合の最終手段。無内容な相槌ではなく、
    その手番で伝えるべき情報（CO・報告・投票先）を必ず含む。
    """
    parts: list[str] = []
    if decision.co and decision.co != SILENT:
        parts.append(f"私は{_spoken(decision.co)}です。")
    else:
        parts.append("私は役職を明かしません。")

    if decision.claim:
        parts.append(
            f"{decision.claim.target}さんを占った結果は{decision.claim.result}でした。"
        )

    if decision.suspect and decision.suspect != decision.vote:
        parts.append(f"{decision.suspect}さんの発言が一番引っかかっています。")

    if decision.vote == SKIP:
        parts.append("今回は処刑なしを選びます。")
    else:
        parts.append(
            f"私は{decision.vote}さんに投票します。皆さんも{decision.vote}さんに票を集めてください。"
        )
    return "".join(parts)
