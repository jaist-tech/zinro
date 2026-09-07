"""決定の構造化・検証のテスト。

旧実装は日本語の発言から投票先を正規表現で推測していた。この層が
存在すること自体が「投票が乱数になる」問題の構造的な解決になっている。
"""

import random
import re

import pytest

from zinro.decision import (
    NONE_SENTINEL,
    Decision,
    DecisionRejected,
    co_choices,
    decision_schema,
    fallback_decision,
    parse_decision,
)
from zinro.roles import Role
from zinro.state import SKIP, Claim, Divination, GameState

PLAYERS = ("A", "B", "C", "D", "USER")
COMBO = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)


def make_state(divined=("B", "A", "人狼"), human="USER"):
    state = GameState(
        players=PLAYERS,
        roles={
            "A": Role.WEREWOLF,
            "B": Role.SEER,
            "C": Role.HUNTER,
            "D": Role.VILLAGER,
            "USER": Role.MAYOR,
        },
        human=human,
        selected_roles=COMBO,
        divination=Divination(*divined) if divined else None,
    )
    return state


def payload(**kwargs):
    base = {
        "co": "村人",
        "claim_target": NONE_SENTINEL,
        "claim_result": NONE_SENTINEL,
        "suspect": "A",
        "vote": "A",
        "reason": "怪しい",
    }
    base.update(kwargs)
    return base


# ---------------------------------------------------------------- 旧実装の穴
def test_japanese_prose_no_longer_decides_the_vote():
    """旧 ``parse_vote`` の fallback は ``\\b(A|B|C|D)\\b`` だった。

    Python の ``\\w`` は Unicode 対応なので「Bさん」の ``さ`` も単語文字。
    つまり ``\\bB\\b`` はマッチせず、投票先は乱数に落ちていた。
    """
    assert re.search(r"\b(A|B|C|D)\b", "私はBさんに投票します。") is None


def test_the_vote_comes_from_a_validated_enum_instead():
    state = make_state()
    schema = decision_schema(state, "B")
    assert schema["properties"]["vote"]["enum"] == ["A", "C", "D", "USER", SKIP]
    assert "B" not in schema["properties"]["vote"]["enum"]  # 自己投票は不可能


# ---------------------------------------------------------------- 検証
def test_self_vote_is_rejected():
    state = make_state()
    with pytest.raises(DecisionRejected, match="投票先"):
        parse_decision(payload(vote="B", suspect="A"), state, "B")


def test_unknown_player_is_rejected():
    state = make_state()
    with pytest.raises(DecisionRejected):
        parse_decision(payload(vote="Z"), state, "C")


def test_co_of_a_role_not_in_play_is_rejected():
    state = make_state()
    with pytest.raises(DecisionRejected, match="場に存在しない"):
        parse_decision(payload(co="独裁"), state, "C")


def test_co_choices_cover_the_roles_in_play_plus_silence():
    state = make_state()
    assert co_choices(state) == ["人狼", "占い", "狩人", "村人", "村長", "黙秘"]


def test_co_cannot_change_between_rounds():
    """旧実装はラウンド間の一貫性を機械的に検査していなかった。"""
    state = make_state()
    state.commitments["C"].co = "狩人"
    with pytest.raises(DecisionRejected, match="既に「狩人」"):
        parse_decision(payload(co="村人"), state, "C")


def test_seer_co_without_a_report_is_rejected():
    state = make_state()
    with pytest.raises(DecisionRejected, match="占い先と結果"):
        parse_decision(payload(co="占い"), state, "C")


def test_the_true_seer_cannot_misreport():
    """真占い師が嘘をつくと議論が破綻し、観客が追えなくなる。"""
    state = make_state(divined=("B", "A", "人狼"))
    with pytest.raises(DecisionRejected, match="実際の占い結果"):
        parse_decision(
            payload(co="占い", claim_target="C", claim_result="人狼", vote="C"),
            state,
            "B",
        )


def test_the_true_seer_must_come_out_as_seer():
    state = make_state(divined=("B", "A", "人狼"))
    with pytest.raises(DecisionRejected, match="本物の占い師"):
        parse_decision(payload(co="村人"), state, "B")


def test_the_true_seer_reporting_truthfully_is_accepted():
    state = make_state(divined=("B", "A", "人狼"))
    decision = parse_decision(
        payload(co="占い", claim_target="A", claim_result="人狼", vote="A"), state, "B"
    )
    assert decision.claim == Claim("A", "人狼")
    assert decision.vote == "A"


def test_a_werewolf_may_fake_a_seer_report():
    """人狼の対抗 CO は正当な戦術なので通す。"""
    state = make_state()
    decision = parse_decision(
        payload(co="占い", claim_target="B", claim_result="人狼", suspect="B", vote="B"),
        state,
        "A",
    )
    assert decision.claims_seer
    assert decision.claim == Claim("B", "人狼")


def test_a_report_cannot_be_rewritten_later():
    state = make_state()
    state.commitments["A"].co = "占い"
    state.commitments["A"].claim = Claim("B", "人狼")
    with pytest.raises(DecisionRejected, match="報告内容"):
        parse_decision(
            payload(co="占い", claim_target="C", claim_result="人狼", suspect="C", vote="C"),
            state,
            "A",
        )


def test_a_report_without_a_seer_co_is_dropped_silently():
    state = make_state()
    decision = parse_decision(
        payload(co="村人", claim_target="B", claim_result="人狼", vote="B"), state, "C"
    )
    assert decision.claim is None


def test_skip_is_an_accepted_vote():
    state = make_state()
    assert parse_decision(payload(vote=SKIP), state, "C").vote == SKIP


# ---------------------------------------------------------------- 代替手
def test_fallback_is_always_a_legal_vote():
    state = make_state()
    for seed in range(30):
        for player in PLAYERS:
            decision = fallback_decision(state, player, random.Random(seed))
            assert decision.vote != player
            assert decision.vote in {*PLAYERS, SKIP} - {player}


def test_fallback_never_uses_the_banned_filler_phrase():
    """旧実装の代替値 '様子を見ています。' はプロンプトが禁じている表現。"""
    from zinro.agent import compose_utterance

    state = make_state()
    for player in PLAYERS:
        decision = fallback_decision(state, player, random.Random(1))
        text = compose_utterance(decision, player)
        assert "様子を見" not in text
        assert len(text) > 20


def test_fallback_seer_reports_the_real_result():
    state = make_state(divined=("B", "A", "人狼"))
    decision = fallback_decision(state, "B", random.Random(0))
    assert decision.co == "占い"
    assert decision.claim == Claim("A", "人狼")
    assert decision.vote == "A"


def test_fallback_wolf_targets_its_accuser():
    state = make_state()
    state.commitments["B"].co = "占い"
    state.commitments["B"].claim = Claim("A", "人狼")
    decision = fallback_decision(state, "A", random.Random(0))
    assert decision.vote == "B"


def test_fallback_respects_an_existing_co():
    state = make_state()
    state.commitments["C"].co = "狩人"
    assert fallback_decision(state, "C", random.Random(0)).co == "狩人"


# ---------------------------------------------------------------- 後出し CO
def test_a_wolf_may_counter_co_after_being_accused():
    """黒出しされた人狼の対抗 CO はワンナイト人狼の定石。

    CO を完全に固定した最初の実装では、1 巡目に村人を名乗った人狼が
    2 巡目で占い師を騙れず、実対局で明らかに弱くなった。
    """
    state = make_state()
    state.commitments["A"].note_co("村人")
    decision = parse_decision(
        payload(co="占い", claim_target="B", claim_result="人狼", suspect="B", vote="B"),
        state,
        "A",
    )
    assert decision.co == "占い"
    assert decision.claim == Claim("B", "人狼")


def test_a_special_co_cannot_be_abandoned():
    state = make_state()
    state.commitments["C"].note_co("狩人")
    with pytest.raises(DecisionRejected, match="変えたり取り消したり"):
        parse_decision(payload(co="村人"), state, "C")


def test_a_special_co_cannot_be_swapped_for_another():
    state = make_state()
    state.commitments["C"].note_co("狩人")
    with pytest.raises(DecisionRejected, match="変えたり取り消したり"):
        parse_decision(
            payload(co="占い", claim_target="A", claim_result="人狼", vote="A"),
            state,
            "C",
        )


def test_the_switch_is_recorded_so_others_can_use_it():
    """後出し CO は許すが隠さない。疑う材料として公開情報にする。"""
    from zinro.prompts import claims_table

    state = make_state()
    state.commitments["A"].note_co("村人")
    state.commitments["A"].note_co("占い")
    state.commitments["A"].claim = Claim("B", "人狼")
    assert state.commitments["A"].switched
    assert state.commitments["A"].co_history == ["村人"]
    assert "以前は「村人」" in claims_table(state, "USER")


def test_a_weak_claim_is_not_treated_as_a_commitment():
    state = make_state()
    for weak in ("村人", "村長", "黙秘"):
        state.commitments["C"].co = weak
        state.commitments["C"].co_history = []
        assert state.commitments["C"].is_weak
