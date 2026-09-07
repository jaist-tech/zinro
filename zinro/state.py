"""対局の可変状態。

旧実装は ``dict[str, str]`` と裸の文字列リストで状態を持ち回していたため、
「誰が何を CO したか」を横断的に検証できなかった。CO と占い報告を
``Commitment`` として明示的に記録し、ラウンド間の一貫性を機械的に検査できるようにする。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .roles import Role

PlayerId = str

#: 「処刑なし」を選ぶ投票先。
SKIP = "SKIP"
#: CO しないことを明示する選択肢。
SILENT = "黙秘"


@dataclass(slots=True, frozen=True)
class Claim:
    """占い結果としての公開主張（真偽は問わない）。"""

    target: PlayerId
    result: str  # Role.WEREWOLF.jp または Role.VILLAGER.jp

    def describe(self) -> str:
        return f"{self.target} は {self.result}"


#: 「まだ本格的に名乗っていない」に等しい弱い主張。ここからの後出し CO は許す。
WEAK_CLAIMS: frozenset[str] = frozenset({"村人", "村長", SILENT})


@dataclass(slots=True)
class Commitment:
    """あるプレイヤーが公の場で確定させた立場。

    ワンナイト人狼では、黒出しされた人狼が占い師を騙って対抗 CO するのが
    定石なので、``村人``/``黙秘`` からの後出し CO は許可する。一方で
    いちど名乗った特殊役職を捨てたり別の役職に乗り換えるのは認めない。
    乗り換えを機械的に禁じるだけだと人狼が反撃できず弱くなりすぎ、
    かといって自由にすると議論が破綻するため、履歴を残して
    「以前は別の役職を名乗っていた」ことを公開情報にする。
    """

    co: str | None = None
    claim: Claim | None = None
    co_history: list[str] = field(default_factory=list)

    @property
    def has_co(self) -> bool:
        return self.co is not None and self.co != SILENT

    @property
    def is_weak(self) -> bool:
        return self.co is None or self.co in WEAK_CLAIMS

    @property
    def switched(self) -> bool:
        """特殊役職 CO の前に別の名乗りがあったか。"""
        return len([c for c in self.co_history if c != self.co]) > 0

    def note_co(self, co: str) -> None:
        if self.co is not None and self.co != co:
            self.co_history.append(self.co)
        self.co = co


@dataclass(slots=True, frozen=True)
class Divination:
    """夜フェーズの占い結果。"""

    seer: PlayerId
    target: PlayerId
    seen: str

    def describe(self) -> str:
        return f"占い結果: {self.target} は {self.seen}。"


@dataclass(slots=True, frozen=True)
class Utterance:
    round: int
    speaker: PlayerId
    text: str

    def as_log_line(self) -> str:
        return f"{self.speaker}: {self.text}"


@dataclass(slots=True)
class GameState:
    players: tuple[PlayerId, ...]
    roles: dict[PlayerId, Role]
    #: 人間が操作する席。``--auto`` では None。
    human: PlayerId | None
    #: 抽選された 4 役職（村長は含まない）。combos_4 の索引キーになる。
    selected_roles: tuple[Role, ...]
    divination: Divination | None = None
    transcript: list[Utterance] = field(default_factory=list)
    commitments: dict[PlayerId, Commitment] = field(default_factory=dict)
    questions: list[tuple[PlayerId, str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        for player in self.players:
            self.commitments.setdefault(player, Commitment())

    # ---- 参照系 ----
    @property
    def alive(self) -> set[PlayerId]:
        """一夜村では処刑まで誰も欠けないため、常に全員。

        将来複数日に拡張する際の差し替え点として残しておく。
        """
        return set(self.players)

    def npcs(self) -> tuple[PlayerId, ...]:
        return tuple(p for p in self.players if p != self.human)

    def holder_of(self, role: Role) -> PlayerId | None:
        for player in self.players:
            if self.roles[player] is role:
                return player
        return None

    def has_role(self, role: Role) -> bool:
        return self.holder_of(role) is not None

    def secret_lines(self, player: PlayerId) -> list[str]:
        """当該プレイヤーだけが知っている情報。"""
        from .roles import SELF_KNOWLEDGE

        lines = [SELF_KNOWLEDGE[self.roles[player]]]
        if self.divination and self.divination.seer == player:
            lines.append(self.divination.describe())
        return lines

    def vote_options(self, player: PlayerId) -> list[PlayerId]:
        """自分以外の生存者。自己投票は常に不許可。"""
        return sorted(self.alive - {player})

    def public_claims(self) -> dict[PlayerId, Commitment]:
        return {p: c for p, c in self.commitments.items() if c.co or c.claim}

    def record(self, utterance: Utterance) -> None:
        self.transcript.append(utterance)

    def transcript_text(self, limit: int | None = None) -> str:
        items = self.transcript if limit is None else self.transcript[-limit:]
        if not items:
            return "（まだ発言はありません）"
        return "\n".join(u.as_log_line() for u in items)
