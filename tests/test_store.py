from fake_llm import FakeClient
from zinro.config import Settings
from zinro.core import store
from zinro.core.engine import Engine, drive
from zinro.rules import RULESETS


def _names():
    names = {}
    for cls in RULESETS.values():
        names.update({rid: spec.name for rid, spec in cls.roles.items()})
    return names


def test_list_and_describe_finished_game(tmp_log):
    settings = Settings(model="fake", ruleset="onuw", auto=True, seed=1, talk_rounds=1, log_dir=tmp_log)
    engine = Engine(settings, client=FakeClient(settings))
    list(drive(engine, lambda p: ""))

    summaries = store.list_games(tmp_log, _names())
    assert len(summaries) == 1
    s = summaries[0]
    assert s.ruleset == "onuw" and s.human_role is None and not s.resumable
    assert s.outcome == engine.outcome.headline and s.progress_label == "終了"
    assert len(s.deck) == 7

    payload = store.load(tmp_log, s.id)
    text = store.describe(payload, _names())
    assert "## 配役" in text and "## 会話" in text and engine.outcome.headline in text
    assert store.resolve(tmp_log, s.id.split("/")[1]) == s.path


def test_restore_rejects_other_schema():
    import pytest

    with pytest.raises(store.IncompatibleSave):
        store.restore({"schema": 2, "table": {}})
