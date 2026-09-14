"""変種（ルールセット）が実装する境界。

エンジンはこのモジュールの型だけを通じて具体的なルールと会話する。
役職の名前で分岐するコードはエンジン側には置かない。

設計の要点:

* **夜は ``Step`` の列。** 誰が行動するか、GM が場に向けて何と言うか、
  本人に何を選ばせるか、選択をどう卓に反映するかを 1 つの値にまとめる。
  行動者が人間なら ``Prompt`` に、NPC なら LLM への問いに、同じ ``Step`` が
  そのまま使われる。
* **投票の解決も ``Resolution`` という値。** 追加の選択が要る場合
  （狩人の指名など）は ``followup`` に ``Step`` を入れて返す。
  決選投票が要る場合は ``runoff`` に候補を入れて返す。
* **陣営は夜が明けた時点の（最終的な）カードで決まる。** 交換のない変種では
  配った時点と同じになる。
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

from .table import Claim, Fact, PlayerName, RoleId, Seat, Table

TEAM_VILLAGE = "村人陣営"
TEAM_WOLF = "人狼陣営"
TEAM_SOLO = "第三陣営"


@dataclass(slots=True, frozen=True)
class RoleSpec:
    id: RoleId
    name: str
    team: str
    #: 場に向けて読み上げる 1 行の能力説明。
    ability: str
    #: 配られた本人だけに告げる、開始時点の自己認識（一人称）。
    brief: str
    #: 夜に行動する順番。行動しない役職は None。
    night_order: int | None = None


@dataclass(slots=True)
class StepResult:
    """``Step.apply`` の結果。"""

    #: 行動者に告げる事実。
    facts: list[Fact] = field(default_factory=list)
    #: 場に向けた GM の言葉（誰が行動したかは含めない）。
    announce: list[str] = field(default_factory=list)
    #: 投票後の手順であれば、確定した解決。
    resolution: Resolution | None = None


@dataclass(slots=True)
class Step:
    """1 人が 1 回行動する手順。夜の能力にも投票後の能力にも使う。"""

    id: str
    #: 行動する人。None なら「その役職は場にいない」が、GM は線下と同じく
    #: 呼びかけだけは行う（誰が何を持っているかを声で漏らさないため）。
    actor: PlayerName | None
    #: GM が場に向けて言う言葉（例: 「占い師は目を開けてください」）。
    title: str
    #: 行動者への指示。
    instruction: str
    #: 選択肢。None なら選択はなく即座に ``apply`` される。
    options: list[str] | None
    apply: Callable[[Table, str | None], StepResult]
    #: NPC にだけ添える判断の手がかり。
    npc_hint: str = ""


@dataclass(slots=True)
class Resolution:
    tally: dict[str, int]
    eliminated: tuple[PlayerName, ...]
    #: GM が読み上げる説明。
    lines: list[str] = field(default_factory=list)
    #: 空でなければ、この候補だけで再投票する。
    runoff: tuple[PlayerName, ...] = ()
    #: 追加の選択が必要なら、その手順。
    followup: Step | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tally": dict(self.tally),
            "eliminated": list(self.eliminated),
            "lines": list(self.lines),
        }


@dataclass(slots=True, frozen=True)
class Outcome:
    headline: str
    detail: str
    winners: tuple[PlayerName, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "headline": self.headline,
            "detail": self.detail,
            "winners": list(self.winners),
        }


@dataclass(slots=True)
class Deal:
    cards: dict[PlayerName, RoleId]
    center: tuple[RoleId, ...] = ()


class Ruleset(ABC):
    """変種が満たすべき契約。"""

    #: 設定・保存・索引で使う識別子。
    id: str
    title: str
    roles: dict[RoleId, RoleSpec]
    seats: int = 5

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options: dict[str, Any] = dict(options or {})

    # ---------------------------------------------------------------- 配役
    @abstractmethod
    def deal(self, rng: random.Random, seats: tuple[Seat, ...]) -> Deal:
        """カードを配る。``options`` の固定指定や人間の希望役職を反映する。"""

    @abstractmethod
    def deck_names(self, table: Table) -> list[str]:
        """公開情報としての「場に入っているカード」の名前一覧。"""

    # ---------------------------------------------------------------- 説明
    @abstractmethod
    def rules_text(self, table: Table) -> str:
        """この対局に効くルール。GM が開始時に読み上げ、NPC の前提にもなる。"""

    def role_name(self, role: RoleId) -> str:
        return self.roles[role].name

    def brief(self, table: Table, name: PlayerName) -> list[str]:
        """配られた直後に本人へ告げること。"""
        return [self.roles[table.dealt[name]].brief]

    # ---------------------------------------------------------------- 夜
    @abstractmethod
    def night_steps(self, table: Table) -> list[Step]:
        """夜の手順を順番どおりに返す。行動者がいない役職は含めない。"""

    # ---------------------------------------------------------------- 主張
    @abstractmethod
    def claim_choices(self, table: Table, name: PlayerName) -> dict[str, list[str]]:
        """主張スキーマの各欄に入れられる値。

        ``role`` / ``target`` / ``target2`` / ``seen`` の 4 欄。
        """

    @abstractmethod
    def claim_guide(self, table: Table) -> str:
        """欄の意味を役職ごとに説明した短い文。NPC の判断プロンプトに入れる。"""

    @abstractmethod
    def describe_claim(self, claim: Claim) -> str:
        """主張を人が読める 1 文にする。"""

    def normalize_claim(self, table: Table, name: PlayerName, claim: Claim) -> Claim:
        """検査の前に、意味のない欄を落とすなどの整形をする。既定は何もしない。"""
        return claim

    @abstractmethod
    def check_claim(
        self, table: Table, name: PlayerName, claim: Claim
    ) -> list[str]:
        """主張のルール違反を列挙する。空なら受理。

        NPC にだけ適用する。人間の発言から抽出した主張は記録するだけ。
        """

    # ---------------------------------------------------------------- 投票
    @abstractmethod
    def vote_options(
        self, table: Table, name: PlayerName, restrict: tuple[PlayerName, ...] = ()
    ) -> list[str]:
        """投票先の選択肢。``restrict`` があれば決選投票。"""

    @abstractmethod
    def resolve(
        self, table: Table, ballots: dict[PlayerName, str], *, runoff: bool = False
    ) -> Resolution:
        """票を数えて誰が処刑されるかを決める。"""

    @abstractmethod
    def outcome(self, table: Table, resolution: Resolution) -> Outcome:
        """勝敗。"""

    def epilogue(self, table: Table) -> list[str]:
        """種明かしのあとに GM が補足する説明（夜に何が起きたか）。既定は無し。"""
        return []

    # ---------------------------------------------------------------- 陣営
    def team_of(self, table: Table, name: PlayerName) -> str:
        """最終的なカードによる陣営。"""
        return self.roles[table.cards[name]].team

    def known_role(self, table: Table, name: PlayerName) -> RoleId:
        """本人が「自分はこれだ」と信じている役職。

        交換のない変種では配られたカード。交換があっても本人が知らなければ
        配られたカードのまま。派生変種が必要に応じて上書きする。
        """
        return table.dealt[name]

    def truth_bound(self, table: Table, name: PlayerName) -> bool:
        """本人が村人陣営だと信じているなら、行動と見たものを偽らない。"""
        return self.roles[self.known_role(table, name)].team == TEAM_VILLAGE

    # ---------------------------------------------------------------- NPC への助言
    def strategy_hint(self, table: Table, name: PlayerName) -> str:
        """役職ごとの立ち回りの手引き。空でもよい。"""
        return ""

    def voice_hint(self, table: Table, name: PlayerName) -> str:
        """口調の参考になる発言例。空でもよい。"""
        return ""

    def stakes(self, table: Table, name: PlayerName) -> str:
        """投票直前に言い直す「あなたにとっての勝ち」。"""
        return ""
