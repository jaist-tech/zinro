"""UI 向けの対局セッション。イベント列を「画面に出す状態」に畳み込む。

Gradio に依存しないので UI なしでテストできる。``pending`` が ``Prompt`` を
保持するので、UI は入力の種類と選択肢を確実に知れる。
"""

from __future__ import annotations

from typing import Any, Iterator

from ..config import Settings
from . import events as ev
from . import store
from .engine import Engine

AVATARS = ("🧠", "🦉", "🦊", "🐻", "🐰", "🐱", "🦝", "🐸", "🐨", "🐼")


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
        self.human: str | None = None
        self._avatars: dict[str, str] = {}
        self._live_speaker: str | None = None

    def avatar(self, name: str) -> str:
        if name not in self._avatars:
            self._avatars[name] = AVATARS[len(self._avatars) % len(AVATARS)]
        return self._avatars[name]

    def _label(self, name: str) -> str:
        mark = "（あなた）" if name == self.human else ""
        return f"**{self.avatar(name)} {name}{mark}**"

    def _log(self, line: str) -> None:
        self.system.append(line)

    def _bubble(self, speaker: str, text: str) -> None:
        role = "user" if speaker == self.human else "assistant"
        self.messages.append({"role": role, "content": f"{self._label(speaker)}\n\n{text}"})

    def _gm(self, text: str) -> None:
        self.messages.append({"role": "assistant", "content": f"🎙️ *GM: {text}*"})

    def _begin_live(self, speaker: str) -> None:
        self._live_speaker = speaker
        self.messages.append(
            {"role": "assistant", "content": f"{self._label(speaker)}\n\n_考えています…_"}
        )

    def _extend_live(self, speaker: str, delta: str) -> None:
        if self._live_speaker != speaker or not self.messages:
            self._begin_live(speaker)
        current = self.messages[-1]["content"]
        if current.endswith("_考えています…_"):
            current = current[: -len("_考えています…_")]
        self.messages[-1]["content"] = current + delta

    def _settle_live(self, speaker: str, text: str) -> None:
        if self._live_speaker == speaker and self.messages:
            self.messages[-1]["content"] = f"{self._label(speaker)}\n\n{text}"
        else:
            self._bubble(speaker, text)
        self._live_speaker = None

    def absorb(self, event: ev.Event) -> None:
        match event:
            case ev.Setup():
                self.phase = "配役"
                self.human = event.human
                for seat in event.seats:
                    self.avatar(seat["name"])
                self._log(f"変種: {event.title}")
                self._log(f"座席: {', '.join(s['name'] for s in event.seats)}")
                self._log(f"カード（{len(event.deck)} 枚、中央 {event.center_count}）: {'、'.join(event.deck)}")
                if event.human:
                    self._log(f"あなたは {event.human} です。")
                self.rules = event.rules
            case ev.RoleReveal():
                lines = "\n".join(f"- {line}" for line in event.lines)
                self.role_card = (
                    f"### あなたは {self.avatar(event.player)} **{event.player}**\n"
                    f"NPC からは「{event.player}さん」と呼ばれます。\n\n"
                    f"#### カード: {event.role}\n{lines}"
                )
            case ev.PrivateInfo():
                lines = "\n".join(f"- **{line}**" for line in event.lines)
                self.role_card += f"\n\n#### 夜に知ったこと\n{lines}"
            case ev.Narration():
                self.phase = {"night": "夜", "day": "話し合い", "vote": "投票", "resolve": "処刑", "reveal": "種明かし"}.get(event.kind, self.phase)
                self._gm(event.text)
                self._log(f"GM: {event.text}")
            case ev.DiscussionStart():
                self._log(f"--- 話し合い（{event.rounds} 周）---")
            case ev.SpeechStart():
                self._begin_live(event.speaker)
            case ev.SpeechDelta():
                self._extend_live(event.speaker, event.delta)
            case ev.Speech():
                self._settle_live(event.speaker, event.text)
                if event.claim:
                    self._log(f"[主張] {event.speaker}: {event.claim}")
            case ev.VotesRevealed():
                label = "決選投票" if event.runoff else "投票"
                rows = "、".join(f"{v} → {t}" for v, t in event.ballots.items())
                self._gm(f"{label}の結果: {rows}")
                self._log(f"{label}: {rows}")
            case ev.RunoffStart():
                self.phase = "決選投票"
            case ev.Resolved():
                rows = "  ".join(f"{k}:{v}票" for k, v in event.tally.items())
                self._log(f"集計 — {rows}")
            case ev.Reveal():
                rows = []
                for name, card in event.cards.items():
                    dealt = event.dealt[name]
                    rows.append(f"{name}={card}" + (f"（配られたのは {dealt}）" if dealt != card else ""))
                if event.center:
                    rows.append(f"中央={'、'.join(event.center)}")
                self._gm("カードを表にします。 " + "  ".join(rows))
                self._log("種明かし: " + "  ".join(rows))
                if self.human and event.cards.get(self.human) != event.dealt.get(self.human):
                    self.role_card += (
                        f"\n\n#### 朝の時点のあなたのカード: **{event.cards[self.human]}**\n"
                        f"配られたのは {event.dealt[self.human]} でしたが、夜のうちに入れ替えられていました。"
                    )
            case ev.GameOver():
                self.phase = "終了"
                self.finished = True
                usage = event.usage or {}
                self.result = (
                    f"### {event.headline}\n{event.detail}\n\n"
                    f"**勝者**: {'、'.join(event.winners) or 'なし'}\n\n"
                    f"LLM 呼び出し {usage.get('calls', 0)} 回 / 合計 {usage.get('total_seconds', 0)} 秒"
                )
                self._log(f"【決着】{event.headline}")
            case ev.Resumed():
                self._log(f"前回の対局を再開しました（{event.game_id}）")
            case ev.Saved():
                self.game_id = event.game_id
            case ev.Note():
                self._log(event.text)
            case ev.Prompt():
                self.phase = {
                    "speech": "あなたの発言", "vote": "投票",
                    "runoff": "決選投票", "step": "あなたの行動",
                }.get(event.kind, self.phase)

    @property
    def system_text(self) -> str:
        return "\n".join(self.system[-400:])


class Session:
    """1 対局分のエンジン駆動。"""

    def __init__(
        self,
        settings: Settings,
        resume: store.SavedGame | None = None,
        client: Any = None,
    ) -> None:
        self.settings = settings
        self.engine = Engine(settings, client=client, resume=resume)
        self.settings = self.engine.settings
        self.view = View()
        self._generator = self.engine.run()
        self._to_send: Any = None
        self.pending: ev.Prompt | None = None
        self.done = False

    def pump(self) -> Iterator[ev.Event]:
        """次の ``Prompt`` か対局終了まで進める。イベントごとに ``yield``。"""
        while not self.done:
            try:
                event = self._generator.send(self._to_send)
            except StopIteration:
                self.done = True
                self.pending = None
                return
            self._to_send = None
            self.view.absorb(event)
            yield event
            if self.done:  # 進行中に停止要求が来た
                break
            if isinstance(event, ev.Prompt):
                self.pending = event
                return
        # cancel() は generator の実行中に来たので閉じられなかった。
        # 中にいたのはこちらなので、降りたいまここで閉じる。
        self._close()

    def reply(self, value: str) -> Iterator[ev.Event]:
        if self.pending is None:
            return
        self.pending = None
        self._to_send = value
        yield from self.pump()

    def _close(self) -> None:
        try:
            self._generator.close()
        except ValueError:
            # 別のスレッドがまだ generator を回している。そちらが done を見て降り、
            # 自分で閉じる。
            pass

    def cancel(self) -> None:
        """停止要求。進行中なら、次の区切りで降りる。"""
        self.done = True
        self.pending = None
        self._close()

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
    def prompt_message(self) -> str:
        if self.done:
            return "対局は終了しました。"
        if self.pending is None:
            return "NPC が考えています…"
        return self.pending.message
