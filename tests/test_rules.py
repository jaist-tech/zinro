"""ルールエンジンの単体テスト。LLM も GPU も不要。"""

import random

import pytest

from zinro.roles import Camp, Role
from zinro.rules import (
    NoExecution,
    apply_dictator,
    assess_winner,
    assign_roles,
    hunter_on_duty,
    resolve_vote,
    select_roles,
    validate_role_set,
)
from zinro.state import SKIP

PLAYERS = ("A", "B", "C", "D", "USER")


def roles_of(*roles):
    return dict(zip(PLAYERS, roles))


# ---------------------------------------------------------------- 役職抽選
@pytest.mark.parametrize("seed", range(40))
def test_selection_always_contains_a_werewolf(seed):
    """人狼不在だと市民陣営がほぼ自動的に勝つため、必ず含める。"""
    selected = select_roles(random.Random(seed))
    assert Role.WEREWOLF in selected
    assert len(set(selected)) == 4


def test_selection_can_opt_out_of_the_guarantee():
    seen = {
        Role.WEREWOLF in select_roles(random.Random(s), guarantee_wolf=False)
        for s in range(60)
    }
    assert seen == {True, False}


def test_fixed_roles_rejects_duplicates():
    """旧実装は重複を素通しし、戦略が空のまま対局を続けていた。"""
    with pytest.raises(ValueError, match="重複"):
        validate_role_set((Role.WEREWOLF, Role.WEREWOLF, Role.SEER, Role.VILLAGER))


def test_fixed_roles_rejects_wrong_count():
    with pytest.raises(ValueError, match="4 つ"):
        validate_role_set((Role.WEREWOLF, Role.SEER))


def test_mayor_cannot_be_requested():
    with pytest.raises(ValueError, match="村長"):
        validate_role_set((Role.MAYOR, Role.SEER, Role.HUNTER, Role.VILLAGER))


# ---------------------------------------------------------------- 配布
def test_assignment_gives_everyone_exactly_one_role():
    selected = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    assigned = assign_roles(random.Random(3), PLAYERS, selected)
    assert set(assigned) == set(PLAYERS)
    assert sorted(r.jp for r in assigned.values()) == sorted(
        r.jp for r in (*selected, Role.MAYOR)
    )


def test_the_human_is_not_always_the_mayor():
    """旧実装は USER を村長に固定しており、複玩性がなかった。"""
    selected = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    drawn = {
        assign_roles(random.Random(s), PLAYERS, selected)["USER"] for s in range(60)
    }
    assert len(drawn) > 1
    assert Role.MAYOR in drawn


# ---------------------------------------------------------------- 投票集計
def test_plurality_executes_the_top_player():
    result = resolve_vote({"A": "B", "B": "C", "C": "B", "D": "B", "USER": "C"})
    assert result.executed == "B"
    assert result.reason is None


def test_tie_is_reported_with_runoff_candidates():
    result = resolve_vote({"A": "B", "B": "A", "C": "B", "D": "A", "USER": "C"})
    assert result.executed is None
    assert result.reason is NoExecution.TIE
    assert result.tied == ("A", "B")
    assert result.needs_runoff


def test_second_tie_is_distinguished_from_the_first():
    result = resolve_vote({"A": "B", "B": "A"}, after_runoff=True)
    assert result.reason is NoExecution.TIE_AFTER_RUNOFF


def test_skip_majority_is_not_reported_as_a_tie():
    """旧実装は SKIP 最多も『同票』と表示していた。"""
    result = resolve_vote({"A": SKIP, "B": SKIP, "C": SKIP, "D": "A", "USER": "B"})
    assert result.executed is None
    assert result.reason is NoExecution.SKIP_MAJORITY
    assert not result.needs_runoff


def test_single_player_tied_with_skip_needs_no_runoff():
    result = resolve_vote({"A": "B", "B": SKIP})
    assert result.executed is None
    assert result.tied == ()
    assert not result.needs_runoff


# ---------------------------------------------------------------- 独裁者
def test_dictator_redirects_the_execution():
    roles = roles_of(Role.DICTATOR, Role.WEREWOLF, Role.SEER, Role.VILLAGER, Role.MAYOR)
    ballots = {"A": "B", "B": "A", "C": "A", "D": "A", "USER": "A"}
    effect = apply_dictator("A", ballots, roles)
    assert effect is not None
    assert effect.redirected_to == "B"


def test_dictator_voting_skip_nullifies_without_a_target():
    """旧実装はこの経路で『同票』と表示し、理由を誤っていた。"""
    roles = roles_of(Role.DICTATOR, Role.WEREWOLF, Role.SEER, Role.VILLAGER, Role.MAYOR)
    effect = apply_dictator("A", {"A": SKIP}, roles)
    assert effect is not None and effect.redirected_to is None


def test_no_dictator_effect_for_other_roles():
    roles = roles_of(Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER, Role.MAYOR)
    assert apply_dictator("A", {"A": "B"}, roles) is None
    assert apply_dictator(None, {"A": "B"}, roles) is None


# ---------------------------------------------------------------- 狩人
def test_hunter_acts_only_when_nobody_was_executed():
    roles = roles_of(Role.HUNTER, Role.WEREWOLF, Role.SEER, Role.VILLAGER, Role.MAYOR)
    assert hunter_on_duty(None, roles) == "A"
    assert hunter_on_duty("B", roles) is None


def test_no_hunter_in_play_means_no_action():
    roles = roles_of(Role.MADMAN, Role.WEREWOLF, Role.SEER, Role.VILLAGER, Role.MAYOR)
    assert hunter_on_duty(None, roles) is None


# ---------------------------------------------------------------- 勝敗判定
def test_executing_the_werewolf_wins_for_citizens():
    roles = roles_of(Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER, Role.MAYOR)
    assert assess_winner("A", roles).camp is Camp.CITIZEN


@pytest.mark.parametrize("victim", ["B", "C", "D", "USER"])
def test_executing_a_non_werewolf_wins_for_wolves(victim):
    roles = roles_of(Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER, Role.MAYOR)
    assert assess_winner(victim, roles).camp is Camp.WEREWOLF


def test_hanged_man_wins_alone_even_with_a_wolf_in_play():
    roles = roles_of(
        Role.WEREWOLF, Role.HANGED_MAN, Role.SEER, Role.VILLAGER, Role.MAYOR
    )
    outcome = assess_winner("B", roles)
    assert outcome.camp is Camp.THIRD
    assert outcome.solo is Role.HANGED_MAN


def test_no_execution_favours_the_wolves():
    roles = roles_of(Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER, Role.MAYOR)
    outcome = assess_winner(None, roles, NoExecution.TIE_AFTER_RUNOFF)
    assert outcome.camp is Camp.WEREWOLF
    assert "同票" in outcome.detail


def test_wolfless_village_is_a_citizen_win():
    roles = roles_of(Role.MADMAN, Role.SEER, Role.HUNTER, Role.VILLAGER, Role.MAYOR)
    assert assess_winner("B", roles).camp is Camp.CITIZEN
    assert assess_winner(None, roles).camp is Camp.CITIZEN


def test_madman_is_seen_as_white_but_counts_as_a_wolf_camp_member():
    assert Role.MADMAN.seen_as == Role.VILLAGER.jp
    assert Role.MADMAN.camp is Camp.WEREWOLF
