from zinro.core.table import Claim, Seat, Table, center_index, center_label, mentioned


def test_center_labels_roundtrip():
    assert center_label(0) == "中央1"
    assert center_index("中央3") == 2
    assert center_index("みお") is None


def test_table_roundtrip_keeps_facts_claims_and_cards():
    t = Table(
        ruleset="x",
        seats=(Seat("a", "human"), Seat("b")),
        dealt={"a": "seer", "b": "robber"},
        center_dealt=("wolf",),
    )
    t.swap_with_center("b", 0)
    t.tell("b", "交換した", step="robber", now="wolf")
    t.announce("夜です")
    t.record("a", "私は占い師です", claim=Claim("占い師", target="b", seen="人狼"), addressed=("b",))
    t.ballots["a"] = "b"

    back = Table.from_dict(t.to_dict())
    assert back.cards == {"a": "seer", "b": "wolf"}
    assert back.center == ["robber"]
    assert back.dealt == t.dealt
    assert back.fact("b", "robber").data["now"] == "wolf"
    assert back.announcements == ["夜です"]
    assert back.transcript[0].claim == Claim("占い師", target="b", seen="人狼")
    assert back.transcript[0].addressed == ("b",)
    assert back.human.name == "a"
    assert back.ballots == {"a": "b"}


def test_current_claim_and_history_track_changes():
    t = Table("x", (Seat("a"), Seat("b")), {"a": "v", "b": "v"}, ())
    t.record("a", "…", claim=Claim("村人"))
    t.record("b", "…")
    t.record("a", "…", claim=Claim("占い師", target="b", seen="人狼"))
    t.record("a", "…")  # 主張に触れない発言は現在の主張を変えない
    assert t.current_claim("a").role == "占い師"
    assert [c.role for c in t.claim_history("a")] == ["村人", "占い師"]
    assert t.current_claim("b") is None
    assert t.spoken_count("a") == 3


def test_mentioned_excludes_speaker():
    assert mentioned("みおさん、けんたは何を見た？", ("みお", "けんた", "りく"), "けんた") == ("みお",)
