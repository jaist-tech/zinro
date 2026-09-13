"""エンジンが外に出すイベント。

旧 GUI は ``run.py`` を subprocess で起動し、stdout を 1 秒ごとに読んで
正規表現でフェーズを推測していた。``python3 run.py``（``-u`` なし）は
パイプ越しだと stdout がブロックバッファされるため、実測で 16 分間
ログが 0 バイトのまま = 画面が永久に空白、という状態だった。
さらに「いま投票を求めているのか発言を求めているのか」を UI が知る術がなかった。

エンジンをイベントの生成器にすることで、CLI も Web も同じ流れを
そのまま描画でき、入力待ちは ``Prompt`` として明示的に表現される。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .roles import Role
from .rules import NoExecution, Outcome, VoteResult
from .state import PlayerId

PromptKind = Literal["speech", "vote", "runoff", "question", "divine", "hunter"]


@dataclass(slots=True)
class Event:
    """基底。"""


@dataclass(slots=True)
class Banner(Event):
    title: str
    lines: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Setup(Event):
    """対局開始時の公開情報。

    場に出ている役職の集合はワンナイト人狼では公開情報であり、
    NPC は戦略ファイル経由でそれを知っている。旧実装は人間にだけ
    伝えていなかったため、情報量で一方的に不利だった。
    """

    players: tuple[PlayerId, ...]
    roles_in_play: tuple[Role, ...]
    human: PlayerId | None
    #: この対局に実際に効くルール。NPC は system プロンプトで受け取っていたのに
    #: 人間には出していなかった。「人狼が誰も襲わないまま終わった」という
    #: 混乱は、一夜で終わる形式だと伝えていないことが原因。
    rules: str = ""


@dataclass(slots=True)
class RoleReveal(Event):
    """人間プレイヤー自身の役職と秘密情報。"""

    player: PlayerId
    role: Role
    secrets: list[str]


@dataclass(slots=True)
class Disclosure(Event):
    """難易度設定に基づく役職開示。"""

    lines: list[str]


@dataclass(slots=True)
class NightResolved(Event):
    public_line: str
    #: 人間が占い師の場合のみ、その結果を入れる。
    private_line: str | None = None


@dataclass(slots=True)
class Resumed(Event):
    """保存された対局を途中から再開した。"""

    game_id: str
    phase: str
    said: int


@dataclass(slots=True)
class Saved(Event):
    """進行状況を書き出した。UI が「保存済み」を出すために使う。"""

    game_id: str


@dataclass(slots=True)
class RoundStart(Event):
    round: int
    total: int


@dataclass(slots=True)
class SpeechStart(Event):
    speaker: PlayerId


@dataclass(slots=True)
class SpeechDelta(Event):
    speaker: PlayerId
    delta: str


@dataclass(slots=True)
class Speech(Event):
    speaker: PlayerId
    text: str
    round: int
    #: デバッグ表示用。確定した決定の要約。
    decision: str | None = None
    #: 再開時に過去の発言を流し直したもの。新しく生成したものではない。
    replayed: bool = False


@dataclass(slots=True)
class Answer(Event):
    responder: PlayerId
    question: str
    text: str
    replayed: bool = False


@dataclass(slots=True)
class VoteCast(Event):
    voter: PlayerId
    choice: str


@dataclass(slots=True)
class VoteTally(Event):
    result: VoteResult
    runoff: bool = False


@dataclass(slots=True)
class RunoffStart(Event):
    candidates: tuple[PlayerId, ...]


@dataclass(slots=True)
class DictatorFired(Event):
    dictator: PlayerId
    redirected_to: PlayerId | None


@dataclass(slots=True)
class HunterFired(Event):
    hunter: PlayerId
    target: PlayerId


@dataclass(slots=True)
class NoExecutionNotice(Event):
    reason: NoExecution


@dataclass(slots=True)
class Executed(Event):
    player: PlayerId
    role: Role


@dataclass(slots=True)
class GameOver(Event):
    outcome: Outcome
    executed: PlayerId | None
    reveal: dict[PlayerId, Role]
    log_path: str | None
    usage: dict[str, object]


@dataclass(slots=True)
class Prompt(Event):
    """人間の入力待ち。呼び出し側は ``generator.send(value)`` で返す。"""

    kind: PromptKind
    message: str
    options: list[str] | None = None
    #: 自由入力を許すか（発言・質問）。
    free_text: bool = False


@dataclass(slots=True)
class Note(Event):
    """デバッグ・進行補助のための表示のみの行。"""

    text: str
