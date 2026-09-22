"""卓の状態。

線下の一夜人狼をそのまま写し取る。卓には座席があり、各座席の前に
カードが 1 枚伏せてある。中央にも数枚伏せてあることがある（墓地）。
夜のあいだにカードは動き、朝になっても誰も自分のカードを確認できない。
プレイヤーが持っているのは「夜に GM から告げられた事実」だけで、
それが ``Fact`` である。

ここには LLM も I/O もルールも入らない。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Literal

PlayerName = str
RoleId = str
Controller = Literal["human", "npc"]

#: 主張の「該当なし」。
NONE = "なし"
#: 役職を名乗らないことを明示する主張。
SILENT = "黙秘"
#: 誰にも投票しない選択肢（変種によっては存在しない）。
NOBODY = "処刑なし"

PHASE_SETUP = "setup"
PHASE_NIGHT = "night"
PHASE_DAY = "day"
PHASE_VOTE = "vote"
PHASE_RUNOFF = "runoff"
PHASE_AFTERMATH = "aftermath"
PHASE_DONE = "done"


def center_label(index: int) -> str:
    """中央のカードの呼び名。0 始まりの添字から 1 始まりの表示へ。"""
    return f"中央{index + 1}"


def center_index(label: str) -> int | None:
    if label.startswith("中央") and label[2:].isdigit():
        return int(label[2:]) - 1
    return None


@dataclass(slots=True, frozen=True)
class Seat:
    name: PlayerName
    controller: Controller = "npc"

    @property
    def is_human(self) -> bool:
        return self.controller == "human"


@dataclass(slots=True, frozen=True)
class Fact:
    """GM から本人だけに告げられた事実。一人称の文で持つ。"""

    text: str
    #: どの手順で得た事実か（再開時の重複防止と表示用）。
    step: str = ""
    #: ルールセットが後で参照する構造化された中身（例: 交換後のカード）。
    data: dict[str, str] = field(default_factory=dict)
    #: この事実を知る本人。1 つの手順が複数人に別々の事実を告げることがある。
    owner: PlayerName = ""


@dataclass(slots=True, frozen=True)
class Claim:
    """公の場で述べた、役職と行動についての主張。真偽は問わない。

    変種ごとの意味づけは ``Ruleset.describe_claim`` が行う。
    たとえば占い師なら ``target`` を占って ``seen`` だった、
    怪盗なら ``target`` と交換して今は ``seen`` である、
    いたずら者なら ``target`` と ``target2`` を入れ替えた、のように使う。
    """

    role: str
    target: str = NONE
    target2: str = NONE
    seen: str = NONE

    @property
    def silent(self) -> bool:
        return self.role == SILENT

    def to_dict(self) -> dict[str, str]:
        return {
            "role": self.role,
            "target": self.target,
            "target2": self.target2,
            "seen": self.seen,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> Claim | None:
        if not raw:
            return None
        return cls(
            role=raw.get("role", SILENT),
            target=raw.get("target", NONE),
            target2=raw.get("target2", NONE),
            seen=raw.get("seen", NONE),
        )


@dataclass(slots=True)
class Utterance:
    index: int
    speaker: PlayerName
    text: str
    #: この発言から抽出した主張。人間も NPC も同じ抽出を通る。
    claim: Claim | None = None
    #: 発言の中で名指しした相手。次に誰が話すかを決めるのに使う。
    addressed: tuple[PlayerName, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "speaker": self.speaker,
            "text": self.text,
            "claim": self.claim.to_dict() if self.claim else None,
            "addressed": list(self.addressed),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Utterance:
        return cls(
            index=int(raw["index"]),
            speaker=raw["speaker"],
            text=raw["text"],
            claim=Claim.from_dict(raw.get("claim")),
            addressed=tuple(raw.get("addressed") or ()),
        )


@dataclass(slots=True)
class Table:
    """1 局ぶんの可変状態。すべて直列化できる。"""

    ruleset: str
    seats: tuple[Seat, ...]
    #: 配った直後のカード。種明かしと「本来の役職」の説明に使う。
    dealt: dict[PlayerName, RoleId]
    center_dealt: tuple[RoleId, ...]
    #: いまのカード。夜の交換で変わる。
    cards: dict[PlayerName, RoleId] = field(default_factory=dict)
    center: list[RoleId] = field(default_factory=list)
    facts: dict[PlayerName, list[Fact]] = field(default_factory=dict)
    #: GM が全員に向けて言った言葉。NPC の文脈にも入る。
    announcements: list[str] = field(default_factory=list)
    transcript: list[Utterance] = field(default_factory=list)
    ballots: dict[PlayerName, str] = field(default_factory=dict)
    runoff_ballots: dict[PlayerName, str] = field(default_factory=dict)
    phase: str = PHASE_SETUP
    #: 適用済みの夜の手順数。再開時に同じ夜を二度やらないため。
    night_done: int = 0

    def __post_init__(self) -> None:
        if not self.cards:
            self.cards = dict(self.dealt)
        if not self.center:
            self.center = list(self.center_dealt)
        for seat in self.seats:
            self.facts.setdefault(seat.name, [])

    # ---------------------------------------------------------------- 参照
    @property
    def names(self) -> tuple[PlayerName, ...]:
        return tuple(seat.name for seat in self.seats)

    @property
    def human(self) -> Seat | None:
        for seat in self.seats:
            if seat.is_human:
                return seat
        return None

    def seat(self, name: PlayerName) -> Seat:
        for seat in self.seats:
            if seat.name == name:
                return seat
        raise KeyError(name)

    def is_human(self, name: PlayerName) -> bool:
        return self.seat(name).is_human

    def others(self, name: PlayerName) -> list[PlayerName]:
        return [n for n in self.names if n != name]

    def holders(self, role: RoleId, *, dealt: bool = False) -> list[PlayerName]:
        source = self.dealt if dealt else self.cards
        return [n for n in self.names if source[n] == role]

    def current_claim(self, name: PlayerName) -> Claim | None:
        for utterance in reversed(self.transcript):
            if utterance.speaker == name and utterance.claim is not None:
                return utterance.claim
        return None

    def claim_history(self, name: PlayerName) -> list[Claim]:
        """名乗りが変わった箇所だけを抜き出した履歴。"""
        history: list[Claim] = []
        for utterance in self.transcript:
            if utterance.speaker != name or utterance.claim is None:
                continue
            if not history or history[-1] != utterance.claim:
                history.append(utterance.claim)
        return history

    def spoken_count(self, name: PlayerName) -> int:
        return sum(1 for u in self.transcript if u.speaker == name)

    def last_utterance(self) -> Utterance | None:
        return self.transcript[-1] if self.transcript else None

    # ---------------------------------------------------------------- 変更
    def announce(self, text: str) -> None:
        self.announcements.append(text)

    def tell(
        self, name: PlayerName, text: str, step: str = "", **data: str
    ) -> Fact:
        fact = Fact(text=text, step=step, data=dict(data), owner=name)
        self.facts[name].append(fact)
        return fact

    def fact(self, name: PlayerName, step: str) -> Fact | None:
        for fact in self.facts.get(name, []):
            if fact.step == step:
                return fact
        return None

    def swap(self, a: PlayerName, b: PlayerName) -> None:
        self.cards[a], self.cards[b] = self.cards[b], self.cards[a]

    def swap_with_center(self, name: PlayerName, index: int) -> None:
        self.cards[name], self.center[index] = self.center[index], self.cards[name]

    def record(self, speaker: PlayerName, text: str, **kw: Any) -> Utterance:
        utterance = Utterance(
            index=len(self.transcript), speaker=speaker, text=text, **kw
        )
        self.transcript.append(utterance)
        return utterance

    # ---------------------------------------------------------------- 直列化
    def to_dict(self) -> dict[str, Any]:
        return {
            "ruleset": self.ruleset,
            "seats": [
                {"name": s.name, "controller": s.controller} for s in self.seats
            ],
            "dealt": dict(self.dealt),
            "center_dealt": list(self.center_dealt),
            "cards": dict(self.cards),
            "center": list(self.center),
            "facts": {
                n: [
                    {"text": f.text, "step": f.step, "data": dict(f.data)}
                    for f in facts
                ]
                for n, facts in self.facts.items()
            },
            "announcements": list(self.announcements),
            "transcript": [u.to_dict() for u in self.transcript],
            "ballots": dict(self.ballots),
            "runoff_ballots": dict(self.runoff_ballots),
            "phase": self.phase,
            "night_done": self.night_done,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Table:
        table = cls(
            ruleset=raw["ruleset"],
            seats=tuple(
                Seat(name=s["name"], controller=s["controller"]) for s in raw["seats"]
            ),
            dealt=dict(raw["dealt"]),
            center_dealt=tuple(raw.get("center_dealt") or ()),
            cards=dict(raw.get("cards") or raw["dealt"]),
            center=list(raw.get("center") or raw.get("center_dealt") or ()),
            facts={
                n: [
                    Fact(
                        text=f["text"],
                        step=f.get("step", ""),
                        data=dict(f.get("data") or {}),
                        owner=n,
                    )
                    for f in facts
                ]
                for n, facts in (raw.get("facts") or {}).items()
            },
            announcements=list(raw.get("announcements") or []),
            transcript=[Utterance.from_dict(u) for u in raw.get("transcript") or []],
            ballots=dict(raw.get("ballots") or {}),
            runoff_ballots=dict(raw.get("runoff_ballots") or {}),
            phase=raw.get("phase", PHASE_SETUP),
            night_done=int(raw.get("night_done", 0)),
        )
        return table


def mentioned(text: str, names: Iterable[PlayerName], speaker: PlayerName) -> tuple[PlayerName, ...]:
    """発言の中で名指しされた相手。発言者自身は除く。"""
    return tuple(n for n in names if n != speaker and n in text)
