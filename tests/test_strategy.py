"""戦略コーパスの索引と組み立てのテスト。

コーパスは 2 層。``_base_guides/<役職>.md`` が役職共通の立ち回り、
``combos_4/<組合せ>/<役職>.md`` が組み合わせ固有。読み込みは連結するだけで、
本文には手を加えない。

以前は共通部分を 141 ファイル全部に書き、読み込み時に正規表現で削っていた。
重複はデータ側にあるのに読み出し側で誤魔化す形で、しかもその正規表現が
本文を誤って削る危険が常にあった。
"""

import itertools
from pathlib import Path

import pytest

from zinro.roles import CANDIDATE_ROLES, Role
from zinro.strategy import StrategyIndex, split_examples

ROOT = Path(__file__).resolve().parents[1]
ALL_ROLES = (*CANDIDATE_ROLES, Role.MAYOR)


@pytest.fixture(scope="module")
def index():
    return StrategyIndex(ROOT)


# ---------------------------------------------------------------- 索引
def test_all_thirty_five_combinations_are_indexed(index):
    assert len(index) == 35


def test_every_four_role_combination_resolves(index):
    """``'_'.join(sorted(...))`` は日本語のコードポイント順になり、

    ディスク上の並びと一致しない。索引なら順序に依存しない。
    """
    for combo in itertools.combinations(CANDIDATE_ROLES, 4):
        assert index.combo_dir(combo) is not None, combo


def test_directory_name_order_does_not_matter(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    shuffled = (Role.VILLAGER, Role.HUNTER, Role.SEER, Role.WEREWOLF)
    assert index.combo_dir(combo) == index.combo_dir(shuffled)


# ---------------------------------------------------------------- 2 層構造
def test_every_role_has_a_shared_base_guide(index):
    for role in ALL_ROLES:
        path = index.base_path(role)
        assert path is not None, role.jp
        assert len(path.read_text(encoding="utf-8")) > 300


def test_every_role_in_every_combination_has_a_combo_guide(index):
    missing = [
        (index.combo_dir(combo).name, role.jp)
        for combo in itertools.combinations(CANDIDATE_ROLES, 4)
        for role in combo
        if index.combo_path(combo, role) is None
    ]
    assert missing == []


def test_a_guide_carries_both_layers(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.SEER)
    assert guide.base and guide.combo
    assert guide.base != guide.combo
    assert guide.combo in guide.tactics and guide.base in guide.tactics


def test_the_mayor_falls_back_to_the_shared_guide_alone(index):
    """村長は 5 人目の席として常に居るが、組み合わせ固有の指針は基本無い。"""
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.MAYOR)
    assert index.combo_path(combo, Role.MAYOR) is None
    assert len(guide.base) > 300
    assert guide


# ---------------------------------------------------------------- 重複の排除
@pytest.mark.parametrize(
    "convention",
    ["HTMLタグ", "一人称", "ctx:secret", "150文字", "300文字", "Round 3", "Round 4"],
)
def test_no_convention_text_survives_anywhere_in_the_corpus(convention):
    """書式や一貫性の規約はコードが強制する。コーパスには書かない。

    以前は 141 ファイル全部に書かれていて、読み込み時に正規表現で
    削っていた。
    """
    hits = [
        str(path)
        for path in ROOT.glob("combos_4/*/*.md")
        if path.name != "README.md" and convention in path.read_text(encoding="utf-8")
    ]
    hits += [
        str(path)
        for path in ROOT.glob("_base_guides/*.md")
        if convention in path.read_text(encoding="utf-8")
    ]
    assert hits == [], f"{convention!r} が残っている: {hits[:3]}"


def test_the_base_guides_are_combination_independent():
    """役職共通の層に、特定の組み合わせの話を書いてはいけない。"""
    for role in ALL_ROLES:
        text = (ROOT / "_base_guides" / f"{role.jp}.md").read_text(encoding="utf-8")
        for other in CANDIDATE_ROLES:
            assert f"{other.jp}がいる" not in text, (role.jp, other.jp)


def test_no_draft_variants_are_left():
    """``_v2`` ``_improved`` ``_template`` といった下書きは残さない。"""
    strays = [
        p.name
        for p in (ROOT / "_base_guides").glob("*.md")
        if any(tag in p.stem for tag in ("_v", "_improved", "_template"))
    ]
    assert strays == []


# ---------------------------------------------------------------- 組み立て
def test_the_combination_layer_survives_a_tight_budget(index):
    """予算を削るときは共通の層から削る。局面に直結するのは組み合わせ側。"""
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.WEREWOLF)
    brief = guide.tactics_brief(len(guide.combo) + 50)
    assert brief.startswith(guide.combo[:40])
    assert len(brief) <= len(guide.combo) + 50


def test_tactics_brief_respects_its_budget(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.WEREWOLF)
    for budget in (400, 900, 1800):
        assert len(guide.tactics_brief(budget)) <= budget


def test_example_utterances_are_kept_for_the_speaking_stage(index):
    """旧実装は ``RAG_STRIP_EXAMPLES`` で発言例を捨てていた。

    決定が済んでいて言い換えるだけの工程では、これが最も有用な材料になる。
    """
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.SEER)
    assert guide.examples
    assert guide.voice_hint()


def test_examples_are_removed_from_the_tactics_body(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.SEER)
    assert "```" not in guide.tactics


def test_split_examples_handles_an_empty_file():
    assert split_examples("") == ("", [])


def test_split_examples_separates_body_and_code():
    body, examples = split_examples("前文\n```\n発言例\n```\n後文")
    assert "発言例" not in body
    assert examples == ["発言例"]
    assert "前文" in body and "後文" in body


def test_an_empty_guide_is_falsy():
    from zinro.strategy import Guide

    assert not Guide("", "", [])
    assert Guide("base", "", [])
