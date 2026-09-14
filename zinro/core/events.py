"""エンジンが外に出すイベント。UI との唯一の契約。

CLI・Gradio・将来のブラウザ前端は、すべてこの列を描画するだけ。
人間の入力が要るところでは ``Prompt`` を出し、``generator.send`` で
答えを受け取る。すべて ``to_dict`` で JSON にできる。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any, Literal

from .table import PlayerName

PromptKind = Literal["step", "speech", "vote", "runoff"]


@dataclass(slots=True)
class Event:
    def to_dict(self) -> dict[str, Any]:
        payload = {"type": type(self).__name__}
        for f in fields(self):
            value = getattr(self, f.name)
            payload[f.name] = value.to_dict() if hasattr(value, "to_dict") else value
        return payload


@dataclass(slots=True)
class Setup(Event):
    """対局開始時の公開情報。GM が卓に向けて読み上げる内容。"""

    ruleset: str
    title: str
    seats: list[dict[str, str]]
    #: 場に入っているカード（枚数ぶん、公開情報）。
    deck: list[str]
    center_count: int
    human: PlayerName | None
    rules: str


@dataclass(slots=True)
class RoleReveal(Event):
    """人間が自分のカードを確認する。"""

    player: PlayerName
    role: str
    lines: list[str]


@dataclass(slots=True)
class Narration(Event):
    """GM の言葉。夜の呼びかけ、朝の合図、投票の合図など。"""

    text: str
    kind: str = "gm"


@dataclass(slots=True)
class PrivateInfo(Event):
    """夜に人間だけが知った事実。"""

    player: PlayerName
    lines: list[str]


@dataclass(slots=True)
class DiscussionStart(Event):
    rounds: int


@dataclass(slots=True)
class SpeechStart(Event):
    speaker: PlayerName


@dataclass(slots=True)
class SpeechDelta(Event):
    speaker: PlayerName
    delta: str


@dataclass(slots=True)
class Speech(Event):
    speaker: PlayerName
    text: str
    index: int
    #: 抽出した主張の説明文（デバッグ表示用）。
    claim: str | None = None
    replayed: bool = False


@dataclass(slots=True)
class VotesRevealed(Event):
    """全員が同時に指を差した結果。"""

    ballots: dict[PlayerName, str]
    runoff: bool = False


@dataclass(slots=True)
class Resolved(Event):
    tally: dict[str, int]
    eliminated: list[PlayerName]
    lines: list[str]


@dataclass(slots=True)
class RunoffStart(Event):
    candidates: list[PlayerName]


@dataclass(slots=True)
class Reveal(Event):
    """全員のカードをめくる。"""

    cards: dict[PlayerName, str]
    dealt: dict[PlayerName, str]
    center: list[str]


@dataclass(slots=True)
class GameOver(Event):
    headline: str
    detail: str
    winners: list[PlayerName]
    log_path: str | None
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Prompt(Event):
    """人間の入力待ち。"""

    kind: PromptKind
    message: str
    options: list[str] | None = None
    free_text: bool = False
    #: 空で答えてよい（無言で番を回す）。
    optional: bool = False


@dataclass(slots=True)
class Saved(Event):
    game_id: str


@dataclass(slots=True)
class Resumed(Event):
    game_id: str
    phase: str


@dataclass(slots=True)
class Note(Event):
    """進行補助・デバッグ用の表示行。"""

    text: str
