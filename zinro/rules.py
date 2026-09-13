"""ルールエンジン。

ここには LLM も I/O も入らない純関数だけを置く。勝敗に関わる判断は
すべてこのモジュールに集約し、単体テストで固定する。

旧実装からの修正点:

* 抽選に人狼を必ず含める（人狼不在だと市民陣営がほぼ自動的に勝つため）。
* 村長の席を抽選に含め、人間が本物の役職を持てるようにする。
* 同票時に決選投票を 1 回行う。
* 「処刑なし」の理由を列挙型で持つ。旧実装は独裁者が SKIP を選んだ場合にも
  「同票」と表示し、狩人の発動理由も曖昧だった。
* 狩人の発動条件を「誰も処刑されなかった場合」に一本化する
  （rule.md の「自分が処刑されなかった場合」は 5 人一夜村では狩人が強すぎる）。
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from enum import Enum

from .roles import CANDIDATE_ROLES, Camp, Role
from .state import SKIP, Divination, PlayerId

#: 投票者 -> 投票先（プレイヤー ID または ``SKIP``）。
Ballots = dict[PlayerId, str]


# ---------------------------------------------------------------- 役職の配布
def select_roles(
    rng: random.Random,
    fixed: tuple[Role, ...] | None = None,
    guarantee_wolf: bool = True,
    must_include: Role | None = None,
) -> tuple[Role, ...]:
    """この対局で使う 4 役職を決める。

    ``guarantee_wolf`` が真なら人狼を必ず含める。勝敗判定は
    「人狼が処刑されたか」を軸にしているため、人狼不在の組み合わせ
    （35 通り中 15 通り）では市民陣営が実質自動的に勝ってしまう。
    """
    if fixed is not None:
        validate_role_set(fixed)
        return tuple(fixed)

    required: list[Role] = []
    if guarantee_wolf:
        required.append(Role.WEREWOLF)
    # 人間が役職を選んだなら、その役職は必ず場に出す。
    # 「占い師を選んだのに占い師が出ない」を起こさないため。
    if must_include is not None and must_include is not Role.MAYOR:
        if must_include not in required:
            required.append(must_include)

    pool = [r for r in CANDIDATE_ROLES if r not in required]
    chosen = [*required, *rng.sample(pool, 4 - len(required))]
    rng.shuffle(chosen)
    return tuple(chosen)


def validate_role_set(roles: tuple[Role, ...] | list[Role]) -> None:
    """``--roles`` で渡された役職集合を検査する。

    旧実装は重複を素通しし、その結果 combos_4 の索引が引けず
    戦略が丸ごと空になっても黙って対局を続けていた。
    """
    if len(roles) != 4:
        raise ValueError(f"役職は 4 つ指定してください（現在: {len(roles)} 個）")
    duplicates = [r.jp for r, n in Counter(roles).items() if n > 1]
    if duplicates:
        raise ValueError(f"役職が重複しています: {', '.join(duplicates)}")
    if Role.MAYOR in roles:
        raise ValueError("村長は 5 人目の席として自動的に配られるため指定できません")


def assign_roles(
    rng: random.Random,
    players: tuple[PlayerId, ...],
    selected: tuple[Role, ...],
    human: PlayerId | None = None,
    human_role: Role | None = None,
) -> dict[PlayerId, Role]:
    """4 役職 + 村長を 5 人にランダムに配る。

    旧実装は村長を USER に固定していたため、人間の役職が毎回同じで
    複玩性がなく、``user_role == "Seer"`` などの分岐は到達不能だった。
    """
    if len(players) != len(selected) + 1:
        raise ValueError(
            f"プレイヤー {len(players)} 人に対して役職 {len(selected)} + 村長 は配れません"
        )
    deck = [*selected, Role.MAYOR]

    if human_role is None:
        rng.shuffle(deck)
        return dict(zip(players, deck))

    if human is None:
        raise ValueError("役職を指定するプレイヤーが指定されていません")
    if human_role not in deck:
        raise ValueError(
            f"{human_role.jp} はこの対局の役職（{'、'.join(r.jp for r in deck)}）に含まれていません"
        )
    deck.remove(human_role)
    rng.shuffle(deck)
    assignment = dict(zip((p for p in players if p != human), deck))
    assignment[human] = human_role
    return {player: assignment[player] for player in players}


# ---------------------------------------------------------------- 夜フェーズ
def divination_candidates(
    players: tuple[PlayerId, ...], seer: PlayerId
) -> list[PlayerId]:
    return sorted(p for p in players if p != seer)


def resolve_divination(
    roles: dict[PlayerId, Role], seer: PlayerId, target: PlayerId
) -> Divination:
    return Divination(seer=seer, target=target, seen=roles[target].seen_as)


# ---------------------------------------------------------------- 投票
class NoExecution(Enum):
    """処刑が発生しなかった理由。"""

    TIE = "同票"
    TIE_AFTER_RUNOFF = "決選投票でも同票"
    SKIP_MAJORITY = "「処刑なし」が最多得票"
    DICTATOR_NULLIFIED = "独裁者が投票を無効化し、処刑なしを選択"


@dataclass(slots=True, frozen=True)
class VoteResult:
    tally: dict[str, int]
    executed: PlayerId | None
    #: 最多得票で並んだプレイヤー（``SKIP`` を除く）。決選投票の対象。
    tied: tuple[PlayerId, ...]
    reason: NoExecution | None

    @property
    def needs_runoff(self) -> bool:
        return self.executed is None and len(self.tied) >= 2


def tally_votes(ballots: Ballots) -> dict[str, int]:
    counts = Counter(ballots.values())
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def resolve_vote(ballots: Ballots, after_runoff: bool = False) -> VoteResult:
    """得票を集計して処刑対象を決める。

    ``SKIP`` も 1 つの選択肢として数える。最多が単独で ``SKIP`` なら処刑なし。
    プレイヤー 2 人以上が最多で並んだ場合は決選投票の対象として返す。
    """
    counts = tally_votes(ballots)
    if not counts:
        return VoteResult({}, None, (), NoExecution.TIE)

    top_count = max(counts.values())
    top = [key for key, n in counts.items() if n == top_count]

    if len(top) == 1:
        if top[0] == SKIP:
            return VoteResult(counts, None, (), NoExecution.SKIP_MAJORITY)
        return VoteResult(counts, top[0], (), None)

    tied = tuple(sorted(k for k in top if k != SKIP))
    if len(tied) >= 2:
        reason = NoExecution.TIE_AFTER_RUNOFF if after_runoff else NoExecution.TIE
        return VoteResult(counts, None, tied, reason)

    # 単独のプレイヤーが SKIP と同数で並んだ場合。決選投票の意味がないので処刑なし。
    return VoteResult(counts, None, (), NoExecution.TIE)


# ---------------------------------------------------------------- 特殊能力
@dataclass(slots=True, frozen=True)
class DictatorEffect:
    dictator: PlayerId
    #: 代わりに処刑される相手。独裁者が SKIP に投じていた場合は None。
    redirected_to: PlayerId | None


def apply_dictator(
    executed: PlayerId | None, ballots: Ballots, roles: dict[PlayerId, Role]
) -> DictatorEffect | None:
    """独裁者が処刑されたとき、投票を無効化して投票先を処刑する。"""
    if executed is None or roles[executed] is not Role.DICTATOR:
        return None
    target = ballots.get(executed, SKIP)
    return DictatorEffect(
        dictator=executed, redirected_to=None if target == SKIP else target
    )


def hunter_on_duty(
    executed: PlayerId | None, roles: dict[PlayerId, Role]
) -> PlayerId | None:
    """誰も処刑されなかった場合に発動できる狩人を返す。

    rule.md は「自分が処刑されなかった場合」と書いているが、それだと
    5 人一夜村で狩人がほぼ確実に 1 人を処刑できてしまい強すぎる。
    README と旧実装の「誰も処刑されなかった場合」を正典とする。
    """
    if executed is not None:
        return None
    for player, role in roles.items():
        if role is Role.HUNTER:
            return player
    return None


# ---------------------------------------------------------------- 勝敗判定
@dataclass(slots=True, frozen=True)
class Outcome:
    camp: Camp
    #: 単独勝利した役職（吊人）。陣営勝利の場合は None。
    solo: Role | None
    detail: str

    @property
    def label(self) -> str:
        if self.solo is not None:
            return f"{self.solo.jp}（単独勝利）"
        return self.camp.value


def assess_winner(
    executed: PlayerId | None,
    roles: dict[PlayerId, Role],
    reason: NoExecution | None = None,
) -> Outcome:
    """処刑結果から勝敗を判定する。"""
    has_werewolf = any(r is Role.WEREWOLF for r in roles.values())

    if executed is None:
        if has_werewolf:
            note = f"（{reason.value}）" if reason else ""
            return Outcome(
                Camp.WEREWOLF, None, f"人狼を処刑できなかったため人狼陣営の勝利{note}"
            )
        return Outcome(Camp.CITIZEN, None, "人狼が不在の平和村のため市民陣営の勝利")

    role = roles[executed]

    if role is Role.HANGED_MAN:
        return Outcome(
            Camp.THIRD, Role.HANGED_MAN, f"{executed}（吊人）が処刑されたため単独勝利"
        )

    if role is Role.WEREWOLF:
        return Outcome(
            Camp.CITIZEN, None, f"{executed}（人狼）を処刑したため市民陣営の勝利"
        )

    if has_werewolf:
        return Outcome(
            Camp.WEREWOLF,
            None,
            f"人狼ではない {executed}（{role.jp}）を処刑したため人狼陣営の勝利",
        )
    return Outcome(Camp.CITIZEN, None, "人狼が不在の平和村のため市民陣営の勝利")


def camp_members(roles: dict[PlayerId, Role], camp: Camp) -> list[PlayerId]:
    return sorted(p for p, r in roles.items() if r.camp is camp)
