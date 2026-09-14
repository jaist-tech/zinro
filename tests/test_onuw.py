import random

import pytest

from conftest import make_table
from zinro.core.ruleset import Resolution
from zinro.core.table import NONE, SILENT, Claim, Seat
from zinro.rules.onuw import (
    DRUNK,
    HUNTER,
    INSOMNIAC,
    MINION,
    ROBBER,
    SEER,
    TANNER,
    TROUBLEMAKER,
    VILLAGER,
    WEREWOLF,
    OneNightRuleset,
)

R = OneNightRuleset()
NAMES = ("a", "b", "c", "d", "e")


def seats(human=None):
    return tuple(Seat(n, "human" if n == human else "npc") for n in NAMES)


# ---------------------------------------------------------------- 配役
def test_default_deck_is_japanese_standard_with_two_center_cards():
    assert sorted(R.deck) == sorted([WEREWOLF, WEREWOLF, SEER, ROBBER, VILLAGER, VILLAGER, VILLAGER])
    deal = R.deal(random.Random(3), seats())
    assert len(deal.cards) == 5 and len(deal.center) == 2
    assert sorted([*deal.cards.values(), *deal.center]) == sorted(R.deck)


def test_parse_deck_accepts_counts_lists_and_presets():
    from zinro.rules.onuw import describe_deck, parse_deck

    assert parse_deck("人狼2 占い師1 怪盗1 村人3") == parse_deck(["人狼", "人狼", "占い師", "怪盗", "村人", "村人", "村人"])
    assert parse_deck("人狼×2、占い師、怪盗、村人×3") == parse_deck("標準")
    assert parse_deck(["人狼2", "村人3"]) == [WEREWOLF, WEREWOLF, VILLAGER, VILLAGER, VILLAGER]
    assert describe_deck(parse_deck("村人3 人狼2 占い師")) == "人狼2 占い師1 村人3"
    with pytest.raises(ValueError):
        parse_deck("人狼2 忍者1")


def test_deal_honours_human_role_and_validates_deck_size():
    deal = OneNightRuleset({"human_role": "怪盗"}).deal(random.Random(1), seats(human="d"))
    assert deal.cards["d"] == ROBBER
    with pytest.raises(ValueError):
        OneNightRuleset({"deck": "人狼2 村人1"})  # 座席より少ない
    with pytest.raises(ValueError):
        OneNightRuleset({"deck": "占い師1 村人6"})  # 人狼がいない
    with pytest.raises(ValueError):
        OneNightRuleset({"human_role": "不眠症者"}).deal(random.Random(1), seats(human="a"))
    big = OneNightRuleset({"deck": "人狼2 占い師1 怪盗1 いたずら者1 村人2 吊人1"})
    assert big.center_count == 3


# ---------------------------------------------------------------- 夜
def full_table(**overrides):
    cards = {"a": WEREWOLF, "b": SEER, "c": ROBBER, "d": TROUBLEMAKER, "e": VILLAGER}
    cards.update(overrides)
    return make_table(R, cards, center=(WEREWOLF, VILLAGER, TANNER))


def test_gm_calls_every_role_in_deck_even_if_absent():
    t = full_table()
    steps = R.night_steps(t)
    assert [s.id for s in steps] == [WEREWOLF, SEER, ROBBER, TROUBLEMAKER]
    t2 = make_table(R, {"a": VILLAGER, "b": VILLAGER, "c": TANNER, "d": WEREWOLF, "e": WEREWOLF}, center=(SEER, ROBBER, TROUBLEMAKER))
    steps = R.night_steps(t2)
    assert [s.actor for s in steps] == ["d", None, None, None]


def test_lone_wolf_may_peek_at_center():
    t = full_table()
    wolf = R.night_steps(t)[0]
    assert "中央1" in wolf.options and "見ない" in wolf.options
    wolf.apply(t, "中央3")
    assert t.fact("a", "werewolf").data["seen"] == "吊人"


def test_two_wolves_know_each_other_and_minion_knows_them():
    t = make_table(R, {"a": WEREWOLF, "b": WEREWOLF, "c": MINION, "d": SEER, "e": VILLAGER}, center=(ROBBER, TROUBLEMAKER, TANNER))
    steps = {s.id: s for s in R.night_steps(t)}
    assert steps[WEREWOLF].options is None
    result = steps[WEREWOLF].apply(t, None)
    assert t.fact("a", "werewolf").data["partners"] == "b"
    # 顔合わせは 2 人ぶんの事実を返す。どちらも持ち主が違う。
    assert [(f.owner, f.data["partners"]) for f in result.facts] == [("a", "b"), ("b", "a")]
    steps[MINION].apply(t, None)
    assert t.fact("c", "minion").data["wolves"] == "a、b"


def test_seer_can_look_at_player_or_two_center_cards():
    t = full_table()
    seer = next(s for s in R.night_steps(t) if s.id == SEER)
    assert "中央1と中央2" in seer.options
    seer.apply(t, "中央1と中央2")
    assert t.fact("b", "seer").data == {"target": "中央1", "target2": "中央2", "seen": "人狼と村人"}


def test_robber_swaps_and_learns_new_role():
    t = full_table()
    robber = next(s for s in R.night_steps(t) if s.id == ROBBER)
    robber.apply(t, "a")
    assert t.cards["c"] == WEREWOLF and t.cards["a"] == ROBBER
    assert R.known_role(t, "c") == WEREWOLF
    assert R.team_of(t, "c") == "人狼陣営" and R.team_of(t, "a") == "村人陣営"
    assert not R.truth_bound(t, "c")


def test_troublemaker_swaps_without_looking():
    t = full_table()
    tm = next(s for s in R.night_steps(t) if s.id == TROUBLEMAKER)
    tm.apply(t, "aとb")
    assert t.cards["a"] == SEER and t.cards["b"] == WEREWOLF
    assert R.known_role(t, "b") == SEER  # 本人は気づかない
    assert R.truth_bound(t, "b")


def test_drunk_and_insomniac():
    t = make_table(R, {"a": DRUNK, "b": INSOMNIAC, "c": ROBBER, "d": VILLAGER, "e": VILLAGER}, center=(WEREWOLF, SEER, TANNER))
    steps = {s.id: s for s in R.night_steps(t)}
    steps[ROBBER].apply(t, "b")
    steps[DRUNK].apply(t, "中央1")
    steps[INSOMNIAC].apply(t, None)
    assert t.cards["a"] == WEREWOLF and R.known_role(t, "a") == DRUNK
    assert R.known_role(t, "b") == ROBBER


# ---------------------------------------------------------------- 投票と勝敗
def test_resolve_needs_two_votes_and_kills_all_tied():
    t = full_table()
    assert R.resolve(t, {"a": "b", "b": "c", "c": "d", "d": "e", "e": "a"}).eliminated == ()
    assert R.resolve(t, {"a": "b", "b": "a", "c": "b", "d": "a", "e": "c"}).eliminated == ("a", "b")


def test_hunter_drags_their_target():
    t = full_table(e=HUNTER)
    res = R.resolve(t, {"a": "e", "b": "e", "c": "e", "d": "a", "e": "a"})
    assert res.eliminated == ("e", "a")


def test_outcomes():
    t = full_table()
    assert R.outcome(t, Resolution({}, ("a",))).headline == "村人陣営の勝利"
    assert R.outcome(t, Resolution({}, ("b",))).headline == "人狼陣営の勝利"
    assert R.outcome(t, Resolution({}, ())).headline == "人狼陣営の勝利"
    no_wolf = make_table(R, {"a": SEER, "b": ROBBER, "c": TROUBLEMAKER, "d": VILLAGER, "e": TANNER}, center=(WEREWOLF, WEREWOLF, VILLAGER))
    assert R.outcome(no_wolf, Resolution({}, ())).headline == "村人陣営の勝利"
    assert R.outcome(no_wolf, Resolution({}, ("a",))).headline == "全員敗北"
    tanner = R.outcome(no_wolf, Resolution({}, ("e",)))
    assert tanner.headline == "吊人の勝利" and tanner.winners == ("e",)
    both = R.outcome(t.__class__.from_dict(t.to_dict()), Resolution({}, ("a", "b")))  # 人狼と占い師
    assert both.headline == "村人陣営の勝利"


def test_minion_outcomes_without_wolves():
    t = make_table(R, {"a": MINION, "b": SEER, "c": ROBBER, "d": VILLAGER, "e": VILLAGER}, center=(WEREWOLF, WEREWOLF, TANNER))
    assert R.outcome(t, Resolution({}, ("b",))).headline == "下っ端の勝利"
    assert R.outcome(t, Resolution({}, ("a",))).headline == "村人陣営の勝利"
    assert R.outcome(t, Resolution({}, ())).headline == "村人陣営の勝利"


# ---------------------------------------------------------------- 主張
def test_truth_bound_seer_cannot_lie_but_wolf_can():
    t = full_table()
    next(s for s in R.night_steps(t) if s.id == SEER).apply(t, "a")
    assert R.check_claim(t, "b", Claim("占い師", target="a", seen="人狼")) == []
    assert R.check_claim(t, "b", Claim("占い師", target="e", seen="人狼")) != []
    assert R.check_claim(t, "b", Claim("村人")) != []
    assert R.check_claim(t, "b", Claim(SILENT)) == []
    # 人狼は何を名乗ってもよい（中身が整っていれば）
    assert R.check_claim(t, "a", Claim("占い師", target="e", seen="村人")) == []
    assert R.check_claim(t, "a", Claim("怪盗", target="b", seen="占い師")) == []
    assert R.check_claim(t, "a", Claim("占い師")) != []


def test_robber_who_became_wolf_may_lie_and_robber_may_claim_new_role():
    t = full_table()
    robber = next(s for s in R.night_steps(t) if s.id == ROBBER)
    robber.apply(t, "a")  # c は今 人狼
    assert R.check_claim(t, "c", Claim("村人")) == []
    t2 = full_table()
    next(s for s in R.night_steps(t2) if s.id == ROBBER).apply(t2, "e")  # c は今 村人
    assert R.check_claim(t2, "c", Claim("怪盗", target="e", seen="村人")) == []
    assert R.check_claim(t2, "c", Claim("怪盗", target="a", seen="村人")) != []
    assert R.check_claim(t2, "c", Claim("村人")) == []
    assert R.check_claim(t2, "c", Claim("占い師", target="a", seen="人狼")) != []


def test_claim_normalisation_and_description():
    t = full_table()
    assert R.normalize_claim(t, "e", Claim("村人", target="a")) == Claim("村人")
    two = R.normalize_claim(t, "b", Claim("占い師", target="中央1", target2="中央2", seen="人狼と村人"))
    assert two.target2 == "中央2"
    assert "中央1 と 中央2" in R.describe_claim(two)
    assert "交換して今は" in R.describe_claim(Claim("怪盗", target="a", seen="人狼"))


def test_epilogue_explains_card_movement_and_brief_warns_about_movers():
    t = full_table()
    steps = {s.id: s for s in R.night_steps(t)}
    steps[ROBBER].apply(t, "a")      # c が人狼を取る
    steps[TROUBLEMAKER].apply(t, "cとe")  # 人狼カードが e へ
    lines = R.epilogue(t)
    assert any("怪盗の c は a とカードを交換し" in l for l in lines)
    assert any("いたずら者の d は c と e のカードを入れ替え" in l for l in lines)
    assert any(l.startswith("e は「村人」として配られましたが、朝の時点では「人狼」") and "知りません" in l for l in lines)
    assert any(R.brief(t, "e")[1].startswith("この山札には") for _ in [0])


def test_deck_presets():
    plain = OneNightRuleset({"deck": "怪盗なし"})
    assert ROBBER not in plain.deck and plain.center_count == 2
    t = make_table(plain, {"a": WEREWOLF, "b": SEER, "c": VILLAGER, "d": VILLAGER, "e": VILLAGER}, center=(WEREWOLF, VILLAGER))
    assert plain.brief(t, "a") == [plain.roles[WEREWOLF].brief]
    assert plain.epilogue(t) == []
    assert TANNER in OneNightRuleset({"deck": "吊人入り"}).deck
