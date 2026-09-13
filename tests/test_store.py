"""保存・再開・一覧のテスト。

再起動をまたいで続きが遊べることを、LLM 無しで確認する。
``Engine.run()`` はジェネレータなので進行位置は本来その局所変数にしか
無い（``pickle`` できない）。ここではその位置がデータから正しく
復元できているかを検査する。
"""

from __future__ import annotations

import json

import pytest

from tests.conftest import ROOT
from tests.test_engine import ScriptedClient
from zinro import events as ev
from zinro import store
from zinro.config import Settings
from zinro.engine import ALL_PLAYERS, Engine
from zinro.roles import Role
from zinro.state import PHASE_DONE, Claim
from zinro.strategy import StrategyIndex

COMBO = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)


@pytest.fixture(scope="module")
def index():
    return StrategyIndex(ROOT)


def make_settings(tmp_path, **kw):
    base = dict(
        model="scripted",
        auto=True,
        seed=1,
        say_rounds=2,
        fixed_roles=COMBO,
        log_dir=tmp_path,
    )
    base.update(kw)
    return Settings(**base)


def run_partial(engine, stop_after):
    """``stop_after`` 件の発言が済んだところで打ち切る（＝プロセス断）。"""
    said = 0
    for event in engine.run():
        if isinstance(event, ev.Speech):
            said += 1
            if said >= stop_after:
                return
    raise AssertionError("途中で止まらずに終わってしまった")


def resume(engine_settings, saved, index):
    return Engine(
        engine_settings,
        client=ScriptedClient(),
        index=index,
        root=str(ROOT),
        resume=saved,
    )


# ---------------------------------------------------------------- 往復
def test_snapshot_and_restore_preserve_the_game(index, tmp_path):
    settings = make_settings(tmp_path)
    engine = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(engine, 4)

    payload = json.loads(engine.log.json_path.read_text("utf-8"))
    state, progress = store.restore(payload)

    original = engine.state
    assert state.players == original.players
    assert {p: r.jp for p, r in state.roles.items()} == {
        p: r.jp for p, r in original.roles.items()
    }
    assert state.selected_roles == original.selected_roles
    assert state.human == original.human
    assert len(state.transcript) == len(original.transcript)
    assert [u.text for u in state.transcript] == [
        u.text for u in original.transcript
    ]
    if original.divination:
        assert state.divination == original.divination
    for player in ALL_PLAYERS:
        before, after = original.commitments[player], state.commitments[player]
        assert after.co == before.co
        assert after.co_history == before.co_history
        assert after.claim == before.claim


def test_a_structured_claim_survives_the_round_trip(index, tmp_path):
    settings = make_settings(tmp_path)
    engine = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(engine, 5)
    engine.state.commitments["A"].note_co("占い")
    engine.state.commitments["A"].claim = Claim("B", "人狼")
    engine._save()

    payload = json.loads(engine.log.json_path.read_text("utf-8"))
    state, _ = store.restore(payload)
    assert state.commitments["A"].claim == Claim("B", "人狼")


# ---------------------------------------------------------------- 昼の途中で再開
def test_resuming_mid_day_finishes_without_gaps_or_duplicates(index, tmp_path):
    settings = make_settings(tmp_path)
    first = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(first, 3)
    said_before = len(first.state.transcript)
    assert said_before == 3

    saved = store.open_game(tmp_path, first.game_id)
    second = resume(settings, saved, index)
    events = list(second.run())

    transcript = second.state.transcript
    assert len(transcript) == settings.say_rounds * len(ALL_PLAYERS)
    seats = [(u.round, u.speaker) for u in transcript]
    assert len(set(seats)) == len(seats), f"重複した手番: {seats}"
    expected = [
        (r, p)
        for r in range(1, settings.say_rounds + 1)
        for p in ALL_PLAYERS
    ]
    assert seats == expected
    assert [e for e in events if isinstance(e, ev.GameOver)]


def test_resuming_replays_the_earlier_speeches(index, tmp_path):
    settings = make_settings(tmp_path)
    first = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(first, 3)
    earlier = [u.text for u in first.state.transcript]

    saved = store.open_game(tmp_path, first.game_id)
    second = resume(settings, saved, index)
    events = list(second.run())

    replayed = [e for e in events if isinstance(e, ev.Speech) and e.replayed]
    assert [e.text for e in replayed] == earlier
    assert [e for e in events if isinstance(e, ev.Resumed)]


def test_the_night_is_not_rerun_on_resume(index, tmp_path):
    """夜をやり直すと占い結果が変わってしまう。"""
    settings = make_settings(tmp_path)
    first = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(first, 2)
    divination = first.state.divination
    assert divination is not None

    saved = store.open_game(tmp_path, first.game_id)
    second = resume(settings, saved, index)
    list(second.run())
    assert second.state.divination == divination


# ---------------------------------------------------------------- 投票の途中で再開
def test_resuming_mid_vote_keeps_the_votes_already_cast(index, tmp_path):
    settings = make_settings(tmp_path)
    first = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))

    # 投票を 2 票受け取ったところで打ち切る。
    cast = 0
    for event in first.run():
        if isinstance(event, ev.VoteCast):
            cast += 1
            if cast >= 2:
                break
    assert len(first.progress.ballots) >= 2

    saved = store.open_game(tmp_path, first.game_id)
    # 落ちたあとに残っているのは「保存された」票だけ。メモリ上の値ではない。
    before = dict(saved.payload["ballots"])
    assert before, "投票が 1 票も保存されていない（途中で落ちると全部やり直しになる）"
    second = resume(settings, saved, index)
    events = list(second.run())

    for voter, choice in before.items():
        assert second.progress.ballots[voter] == choice, "既存の票が失われた"
    assert set(second.progress.ballots) == set(ALL_PLAYERS)
    # 再開後に聞き直されたのは、まだ投票していなかった人だけ。
    asked = {e.voter for e in events if isinstance(e, ev.VoteCast)}
    assert asked == set(ALL_PLAYERS) - set(before)


# ---------------------------------------------------------------- 一覧
def test_a_finished_game_is_not_resumable(index, tmp_path):
    settings = make_settings(tmp_path)
    engine = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    list(engine.run())
    assert engine.progress.phase == PHASE_DONE

    summaries = store.list_games(tmp_path)
    assert len(summaries) == 1
    assert summaries[0].finished
    assert not summaries[0].resumable
    with pytest.raises(store.IncompatibleSave, match="決着"):
        store.open_game(tmp_path, engine.game_id)


def test_an_unfinished_game_is_listed_as_resumable(index, tmp_path):
    settings = make_settings(tmp_path)
    engine = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(engine, 3)

    summaries = store.list_games(tmp_path)
    assert len(summaries) == 1
    summary = summaries[0]
    assert not summary.finished
    assert summary.resumable
    assert summary.said == 3
    assert summary.total_turns == settings.say_rounds * len(ALL_PLAYERS)
    assert "進行中" in summary.progress_label


def test_broken_records_do_not_break_the_listing(tmp_path):
    day = tmp_path / "game" / "20260103"
    day.mkdir(parents=True)
    (day / "game_000001.json").write_text("{ truncated", encoding="utf-8")
    (day / "game_000002.txt").write_text("テキストだけ", encoding="utf-8")
    (day / "game_000003.json").write_text(
        json.dumps(
            {
                "schema": store.SCHEMA_VERSION,
                "status": store.STATUS_IN_PROGRESS,
                "started_at": "2026-01-03T00:00:03",
                "updated_at": "2026-01-03T00:00:03",
                "settings": {"model": "m", "say_rounds": 2},
                "players": ["A", "B", "C", "D", "USER"],
                "human": "USER",
                "assignment": {"A": "人狼"},
                "roles_in_play": ["人狼"],
                "transcript": [],
                "progress": {"phase": "day", "questions_done": False},
                "ballots": {},
                "runoff_ballots": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    summaries = store.list_games(tmp_path)
    assert [s.id for s in summaries] == ["20260103/game_000003"]


def test_restoring_a_record_of_another_schema_is_refused():
    with pytest.raises(store.IncompatibleSave, match="保存形式が違います"):
        store.restore({"schema": 1, "transcript": []})
    with pytest.raises(store.IncompatibleSave, match="保存形式が違います"):
        store.restore({"transcript": []})


def test_records_of_an_older_format_are_ignored(tmp_path):
    """互換コードは持たない。版が違う記録は一覧に出さない。"""
    day = tmp_path / "game" / "20260101"
    day.mkdir(parents=True)
    (day / "game_010101.json").write_text(
        json.dumps(
            {
                "model": "old",
                "assignment": {"A": "人狼"},
                "transcript": [],
                "outcome": {"camp": "市民陣営"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert store.list_games(tmp_path) == []
    assert store.read(day / "game_010101.json") is None


def test_a_claim_must_be_structured():
    assert store._parse_claim({"target": "C", "result": "村人"}) == Claim("C", "村人")
    assert store._parse_claim(None) is None


# ---------------------------------------------------------------- 閲覧
def test_describe_covers_the_whole_game(index, tmp_path):
    settings = make_settings(tmp_path)
    engine = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    list(engine.run())

    text = store.describe(json.loads(engine.log.json_path.read_text("utf-8")))
    assert "#### 発言" in text
    assert "#### 投票" in text
    assert "#### 種明かし" in text
    assert "勝者" in text
    for utterance in engine.state.transcript:
        assert utterance.text in text


def test_describe_hides_the_roles_of_a_game_still_running(index, tmp_path):
    settings = make_settings(tmp_path)
    engine = Engine(settings, client=ScriptedClient(), index=index, root=str(ROOT))
    run_partial(engine, 2)
    text = store.describe(json.loads(engine.log.json_path.read_text("utf-8")))
    assert "この対局はまだ進行中です" in text
    assert "伏せています" in text
