"""UI 向けの対局セッション。

エンジンのイベント列を「画面に出す状態」に畳み込む。Gradio に依存しないので
UI なしでテストできる。

旧 GUI は ``run.py`` を subprocess で起動して stdout を正規表現で読み、
「いま何を入力すべきか」を推測していた。ここでは ``pending`` が
``Prompt`` を保持しているので、UI は入力の種類と選択肢を確実に知れる。
"""

from __future__ import annotations

from typing import Any, Iterator

from . import events as ev
from . import store
from .config import Settings
from .engine import Engine
from .roles import Role
from .state import SKIP, PlayerId
from .strategy import StrategyIndex

AVATARS: dict[str, str] = {
    "A": "🧠",
    "B": "🦉",
    "C": "🦊",
    "D": "🐻",
    "USER": "🙋",
}


def avatar(player: PlayerId) -> str:
    return AVATARS.get(player, "🎭")


class View:
    """画面に表示する内容の蓄積。"""

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []
        self.system: list[str] = []
        self.role_card: str = ""
        self.phase: str = "待機中"
        self.finished: bool = False
        self.result: str = ""
        self.rules: str = ""
        self.game_id: str = ""
        self.resumed_from: str = ""
        self._live_speaker: PlayerId | None = None

    # ---------------- 内部 ----------------
    def _log(self, line: str) -> None:
        self.system.append(line)

    def _bubble(self, speaker: PlayerId, text: str) -> None:
        role = "user" if speaker == "USER" else "assistant"
        self.messages.append(
            {"role": role, "content": f"**{speaker} {avatar(speaker)}**\n\n{text}"}
        )

    def _begin_live(self, speaker: PlayerId) -> None:
        self._live_speaker = speaker
        self.messages.append(
            {
                "role": "assistant",
                "content": f"**{speaker} {avatar(speaker)}**\n\n_考えています…_",
            }
        )

    def _extend_live(self, speaker: PlayerId, delta: str) -> None:
        if self._live_speaker != speaker or not self.messages:
            self._begin_live(speaker)
        current = self.messages[-1]["content"]
        if current.endswith("_考えています…_"):
            current = current[: -len("_考えています…_")]
        self.messages[-1]["content"] = current + delta

    def _settle_live(self, speaker: PlayerId, text: str) -> None:
        if self._live_speaker == speaker and self.messages:
            self.messages[-1]["content"] = (
                f"**{speaker} {avatar(speaker)}**\n\n{text}"
            )
        else:
            self._bubble(speaker, text)
        self._live_speaker = None

    # ---------------- イベント吸収 ----------------
    def absorb(self, event: ev.Event) -> None:
        match event:
            case ev.Setup():
                names = "、".join(role.jp for role in event.roles_in_play)
                self.phase = "セットアップ"
                self._log(f"プレイヤー: {', '.join(event.players)}")
                self._log(f"この対局に出ている役職: {names}")
                if event.human:
                    self._log(f"あなたは {event.human} です。")
                self.rules = event.rules
            case ev.RoleReveal():
                lines = "\n".join(f"- {line}" for line in event.secrets)
                self.role_card = (
                    f"### あなたの役職: {event.role.jp} {avatar(event.player)}\n{lines}"
                )
            case ev.Disclosure():
                self._log("役職開示: " + " / ".join(event.lines))
            case ev.NightResolved():
                self.phase = "夜"
                self._log(event.public_line)
                if event.private_line:
                    self.role_card += f"\n\n**{event.private_line}**"
            case ev.RoundStart():
                self.phase = f"発言 Round {event.round}/{event.total}"
                self._log(f"--- 発言 Round {event.round}/{event.total} ---")
            case ev.SpeechStart():
                self._begin_live(event.speaker)
            case ev.SpeechDelta():
                self._extend_live(event.speaker, event.delta)
            case ev.Speech():
                self._settle_live(event.speaker, event.text)
                if event.decision:
                    self._log(f"[決定] {event.speaker}: {event.decision}")
            case ev.Answer():
                if event.replayed:
                    # 再開時は、質問そのものも流し直さないと会話が片側だけになる。
                    self._bubble("USER", event.question)
                self._bubble(event.responder, event.text)
            case ev.VoteCast():
                self._log(f"{event.voter} の投票: {event.choice}")
            case ev.VoteTally():
                label = "決選投票の結果" if event.runoff else "投票結果"
                rows = "  ".join(
                    f"{'処刑なし' if k == SKIP else k}:{v}票"
                    for k, v in event.result.tally.items()
                )
                self._log(f"{label} — {rows}")
            case ev.RunoffStart():
                self.phase = "決選投票"
                self._log(f"同票のため {', '.join(event.candidates)} で決選投票")
            case ev.DictatorFired():
                target = event.redirected_to or "処刑なし"
                self._log(
                    f"【独裁者】{event.dictator} が投票を無効化 → {target}"
                )
            case ev.NoExecutionNotice():
                self._log(f"処刑なし（{event.reason.value}）")
            case ev.HunterFired():
                self._log(f"【狩人】{event.hunter} が {event.target} を処刑")
            case ev.Executed():
                self._log(f"【処刑】{event.player}（{event.role.jp}）")
            case ev.GameOver():
                self.phase = "終了"
                self.finished = True
                reveal = "  ".join(
                    f"{p}={r.jp}" for p, r in event.reveal.items()
                )
                usage = event.usage
                self.result = (
                    f"### 勝者: {event.outcome.label}\n"
                    f"{event.outcome.detail}\n\n"
                    f"**種明かし**: {reveal}\n\n"
                    f"LLM 呼び出し {usage['calls']} 回 / 合計 {usage['total_seconds']} 秒 "
                    f"/ 平均 {usage['mean_seconds']} 秒"
                )
                self._log(f"【決着】{event.outcome.label}")
                self._log(f"種明かし: {reveal}")
            case ev.Resumed():
                self.resumed_from = event.game_id
                self._log(
                    f"前回の対局を再開しました（{event.game_id} / "
                    f"発言 {event.said} 件まで復元）"
                )
            case ev.Saved():
                self.game_id = event.game_id
            case ev.Note():
                self._log(event.text)
            case ev.Prompt():
                self.phase = _PHASE_LABEL.get(event.kind, self.phase)

    @property
    def system_text(self) -> str:
        return "\n".join(self.system[-400:])


_PHASE_LABEL = {
    "speech": "あなたの発言",
    "vote": "投票",
    "runoff": "決選投票",
    "question": "質問フェーズ",
    "divine": "占い先の選択",
    "hunter": "狩人の能力",
}


class Session:
    """1 対局分のエンジン駆動。"""

    def __init__(
        self,
        settings: Settings,
        index: StrategyIndex | None = None,
        root: str | None = None,
        resume: store.SavedGame | None = None,
    ) -> None:
        self.settings = settings
        self.engine = Engine(settings, index=index, root=root, resume=resume)
        self.view = View()
        self._generator = self.engine.run()
        self._to_send: Any = None
        self.pending: ev.Prompt | None = None
        self.done = False

    # ---------------- 駆動 ----------------
    def pump(self) -> Iterator[ev.Event]:
        """次の ``Prompt`` か対局終了まで進める。イベントごとに ``yield``。"""
        if self.done:
            return
        while True:
            try:
                event = self._generator.send(self._to_send)
            except StopIteration:
                self.done = True
                self.pending = None
                return
            self._to_send = None
            self.view.absorb(event)
            yield event
            if isinstance(event, ev.Prompt):
                self.pending = event
                return

    def reply(self, value: str) -> Iterator[ev.Event]:
        """``Prompt`` に答えて進行を再開する。"""
        if self.pending is None:
            return
        prompt = self.pending
        self.pending = None
        text = (value or "").strip()
        terminator = text.lower() in {"done", "end", "終了", "skip"}
        # 発言はエンジンが ``ev.Speech`` として返してくるので、ここで足すと
        # 同じ吹き出しが 2 つ並ぶ。質問は ``ev.Answer`` が回答者しか載せない
        # ため、こちらで載せないと画面から消えてしまう。
        if prompt.kind == "question" and text and not terminator:
            self.view._bubble("USER", text)
        self._to_send = value
        yield from self.pump()

    def cancel(self) -> None:
        self._generator.close()
        self.done = True
        self.pending = None

    # ---------------- UI 補助 ----------------
    @property
    def awaiting_choice(self) -> list[str] | None:
        if self.pending and self.pending.options and not self.pending.free_text:
            return self.pending.options
        return None

    @property
    def awaiting_text(self) -> bool:
        return bool(self.pending and self.pending.free_text)

    @property
    def question_targets(self) -> list[str] | None:
        """質問フェーズなら、質問できる相手の一覧。

        この ``Prompt`` は以前から ``options`` を持っていたが、
        ``awaiting_choice`` が ``not free_text`` を条件にしていたため
        UI に届かず、利用者は「A: 質問」と手で打つしかなかった。
        """
        if self.pending and self.pending.kind == "question":
            return list(self.pending.options or [])
        return None

    @property
    def prompt_message(self) -> str:
        if self.done:
            return "対局は終了しました。"
        if self.pending is None:
            return "NPC が考えています…"
        return self.pending.message
