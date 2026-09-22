import random

import pytest

from conftest import make_table
from zinro.core.table import NOBODY, NONE, SILENT, Claim, Seat
from zinro.rules.classic import (
    DICTATOR,
    HANGED,
    HUNTER,
    MADMAN,
    MAYOR,
    SEER,
    VILLAGER,
    WEREWOLF,
    ClassicRuleset,
)

R = ClassicRuleset()
NAMES = ("a", "b", "c", "d", "e")


def seats(human=None):
    return tuple(Seat(n, "human" if n == human else "npc") for n in NAMES)


# ---------------------------------------------------------------- 配役
def test_deal_always_has_one_wolf_and_mayor():
    for seed in range(30):
        deal = R.deal(random.Random(seed), seats())
        cards = list(deal.cards.values())
        assert cards.count(WEREWOLF) == 1
        assert cards.count(MAYOR) == 1
        assert len(set(cards)) == 5
        assert deal.center == ()


def test_deal_honours_human_role_and_fixed_roles():
    rules = ClassicRuleset({"human_role": "占い師"})
    deal = rules.deal(random.Random(1), seats(human="c"))
    assert deal.cards["c"] == SEER

    rules = ClassicRuleset({"roles": ["人狼", "占い", "狩人", "村人"]})
    deal = rules.deal(random.Random(1), seats())
    assert set(deal.cards.values()) == {WEREWOLF, SEER, HUNTER, VILLAGER, MAYOR}

    with pytest.raises(ValueError):
        ClassicRuleset({"roles": ["人狼", "人狼", "狩人", "村人"]}).deal(random.Random(1), seats())
    with pytest.raises(ValueError):
        ClassicRuleset({"human_role": "占い師", "roles": ["人狼", "狂人", "狩人", "村人"]}).deal(random.Random(1), seats(human="a"))


# ---------------------------------------------------------------- 夜
def test_seer_step_records_truthful_fact():
    t = make_table(R, {"a": SEER, "b": WEREWOLF, "c": MADMAN, "d": VILLAGER, "e": MAYOR})
    (step,) = R.night_steps(t)
    assert step.actor == "a" and "b" in step.options
    step.apply(t, "b")
    assert t.fact("a", "seer").data == {"target": "b", "seen": "人狼"}
    t2 = make_table(R, {"a": SEER, "b": WEREWOLF, "c": MADMAN, "d": VILLAGER, "e": MAYOR})
    R.night_steps(t2)[0].apply(t2, "c")
    assert t2.fact("a", "seer").data["seen"] == "村人"  # 狂人は白


def test_no_seer_means_no_night_steps():
    t = make_table(R, {"a": HUNTER, "b": WEREWOLF, "c": MADMAN, "d": VILLAGER, "e": MAYOR})
    assert R.night_steps(t) == []


# ---------------------------------------------------------------- 投票
def _table():
    return make_table(R, {"a": SEER, "b": WEREWOLF, "c": DICTATOR, "d": HUNTER, "e": MAYOR})


def test_resolve_single_top_is_executed():
    res = R.resolve(_table(), {"a": "b", "c": "b", "d": "a", "e": "b", "b": "a"})
    assert res.eliminated == ("b",) and not res.runoff and res.followup is None


def test_resolve_tie_asks_for_runoff_then_no_execution():
    t = _table()
    res = R.resolve(t, {"a": "b", "c": "b", "d": "a", "e": "a", "b": NOBODY})
    assert res.eliminated == () and res.runoff == ("a", "b")
    res2 = R.resolve(t, {"a": "b", "c": "b", "d": "a", "e": "a", "b": NOBODY}, runoff=True)
    assert res2.eliminated == () and res2.runoff == ()
    assert res2.followup is not None and res2.followup.actor == "d"  # 狩人が出る


def test_resolve_nobody_majority():
    t = make_table(R, {"a": SEER, "b": WEREWOLF, "c": MADMAN, "d": VILLAGER, "e": MAYOR})
    res = R.resolve(t, {n: NOBODY for n in NAMES})
    assert res.eliminated == () and res.followup is None


def test_dictator_redirects_using_main_ballots():
    t = _table()
    t.ballots = {"a": "c", "b": "c", "d": "c", "c": "b", "e": NOBODY}
    res = R.resolve(t, t.ballots)
    assert res.eliminated == ("b",)
    assert any("独裁者" in line for line in res.lines)

    t.ballots = {"a": "c", "b": "c", "d": "c", "c": NOBODY, "e": NOBODY}
    res = R.resolve(t, t.ballots)
    assert res.eliminated == () and res.followup is not None  # 処刑なし → 狩人


def test_hunter_followup_produces_final_resolution():
    t = _table()
    res = R.resolve(t, {n: NOBODY for n in NAMES})
    result = res.followup.apply(t, "b")
    assert result.resolution.eliminated == ("b",)


# ---------------------------------------------------------------- 勝敗
def test_outcomes():
    t = make_table(R, {"a": SEER, "b": WEREWOLF, "c": HANGED, "d": HUNTER, "e": MAYOR})
    from zinro.core.ruleset import Resolution

    assert R.outcome(t, Resolution({}, ("b",))).headline == "市民陣営の勝利"
    assert R.outcome(t, Resolution({}, ("c",))).winners == ("c",)
    wolves_win = R.outcome(t, Resolution({}, ("d",)))
    assert wolves_win.headline == "人狼陣営の勝利" and wolves_win.winners == ("b",)
    assert R.outcome(t, Resolution({}, ())).headline == "人狼陣営の勝利"
    peaceful = make_table(R, {"a": SEER, "b": MADMAN, "c": HANGED, "d": HUNTER, "e": MAYOR})
    assert R.outcome(peaceful, Resolution({}, ())).headline == "市民陣営の勝利"


# ---------------------------------------------------------------- 主張
def test_claims_choices_and_normalisation():
    t = _table()
    choices = R.claim_choices(t, "a")
    assert "占い師" in choices["role"] and SILENT in choices["role"] and "a" not in choices["target"]
    assert R.normalize_claim(t, "a", Claim("村人", target="b", seen="人狼")) == Claim("村人")


def test_real_seer_must_tell_the_truth_but_fakes_are_free():
    t = _table()
    R.night_steps(t)[0].apply(t, "b")
    assert R.check_claim(t, "a", Claim("村人")) != []
    assert R.check_claim(t, "a", Claim("占い師", target="c", seen="人狼")) != []
    assert R.check_claim(t, "a", Claim("占い師", target="b", seen="人狼")) == []
    # 人狼が占い師を騙って別人を黒出しするのは自由
    assert R.check_claim(t, "b", Claim("占い師", target="d", seen="人狼")) == []
    assert R.check_claim(t, "b", Claim("占い師")) != []  # ただし中身は要る


def test_strong_claims_cannot_be_switched_but_weak_ones_can():
    t = _table()
    t.record("b", "…", claim=Claim("村人"))
    assert R.check_claim(t, "b", Claim("占い師", target="a", seen="人狼")) == []
    t.record("b", "…", claim=Claim("占い師", target="a", seen="人狼"))
    assert R.check_claim(t, "b", Claim("村人")) != []
    assert R.check_claim(t, "b", Claim("占い師", target="c", seen="人狼")) != []
    assert R.check_claim(t, "b", Claim("狩人")) != []  # 場にない役職


def test_describe_claim():
    assert "占って" in R.describe_claim(Claim("占い師", target="b", seen="人狼"))
    assert R.describe_claim(Claim(SILENT)) == "役職を明かしていない"
