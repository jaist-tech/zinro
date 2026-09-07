"""戦略コーパスの索引と整形のテスト。"""

import itertools
from pathlib import Path

import pytest

from zinro.roles import CANDIDATE_ROLES, Role
from zinro.strategy import StrategyIndex, parse_guide

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def index():
    return StrategyIndex(ROOT)


def test_all_thirty_five_combinations_are_indexed(index):
    assert len(index) == 35


def test_every_four_role_combination_resolves(index):
    """旧実装は ``'_'.join(sorted(...))`` でパスを組んでいたが、

    日本語のコードポイント順は ``人狼_占い_村人_狩人`` になり、ディスク上の
    ``人狼_占い_狩人_村人`` と一致しない。毎回 ``os.listdir`` の全走査に
    救われていた。索引なら順序に依存しない。
    """
    for combo in itertools.combinations(CANDIDATE_ROLES, 4):
        assert index.combo_dir(combo) is not None, combo


def test_directory_name_order_does_not_matter(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    shuffled = (Role.VILLAGER, Role.HUNTER, Role.SEER, Role.WEREWOLF)
    assert index.combo_dir(combo) == index.combo_dir(shuffled)


def test_every_role_in_every_combination_has_a_guide(index):
    """村長を含む。旧実装では ``村長.md`` が 35 組合せ中 1 つにしかなく、

    ``--auto`` の村長 NPC の戦略は実測 0 文字だった。
    """
    missing = []
    for combo in itertools.combinations(CANDIDATE_ROLES, 4):
        for role in (*combo, Role.MAYOR):
            if index.guide_path(combo, role) is None:
                missing.append((combo, role.jp))
    assert missing == []


def test_the_mayor_falls_back_to_the_shared_guide(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.MAYOR)
    assert len(guide.tactics) > 200


def test_stale_conventions_are_stripped_from_guides(index):
    """コーパス側に残っていたエンジンと矛盾する記述を落とす。"""
    for combo in itertools.combinations(CANDIDATE_ROLES, 4):
        for role in combo:
            tactics = index.guide(combo, role).tactics
            assert "ctx:secret" not in tactics
            assert "HTMLタグ" not in tactics
            assert "150文字未満" not in tactics
            assert "Round 3" not in tactics
            assert "Round 4" not in tactics


def test_example_utterances_are_kept_for_the_speaking_stage(index):
    """旧実装は ``RAG_STRIP_EXAMPLES`` で発言例を捨てていた。

    決定が済んでいて言い換えるだけの工程では、発言例が最も有用な材料になる。
    """
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.SEER)
    assert guide.examples
    assert guide.voice_hint()


def test_guide_parsing_handles_an_empty_file():
    guide = parse_guide("")
    assert not guide
    assert guide.tactics == "" and guide.examples == []


def test_tactics_brief_respects_its_budget(index):
    combo = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    guide = index.guide(combo, Role.WEREWOLF)
    assert len(guide.tactics_brief(400)) <= 400


def test_the_index_is_found_regardless_of_the_working_directory():
    """旧実装は ``combos_4`` を相対パスで固定していたため、別の

    ディレクトリから起動すると戦略が黙って空になっていた。
    """
    assert len(StrategyIndex()) == 35


def test_an_empty_corpus_is_reported_instead_of_silently_ignored(tmp_path):
    """``index or StrategyIndex(root)`` だと空の索引が falsy になって

    差し替えられ、戦略ゼロで対局が進んでしまう。
    """
    import pytest as _pytest

    from zinro.config import Settings
    from zinro.engine import Engine

    empty = StrategyIndex(tmp_path)
    assert len(empty) == 0
    with _pytest.raises(RuntimeError, match="戦略コーパスが見つかりません"):
        Engine(Settings(), index=empty)
