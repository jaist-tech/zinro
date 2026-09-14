"""エンジンの流れを、ネットワーク無しの ``FakeClient`` で通す。"""

from __future__ import annotations

import pytest

from fake_llm import FakeClient
from zinro.config import Settings
from zinro.core import events as ev
from zinro.core import store
from zinro.core.engine import Engine, drive
from zinro.core.table import PHASE_DONE


def run(settings: Settings, responder=lambda p: "", client=None):
    client = client or FakeClient(settings)
    engine = Engine(settings, client=client)
    events = list(drive(engine, responder))
    return engine, events


def kinds(events):
    return [type(e).__name__ for e in events]


@pytest.mark.parametrize("variant", ["onuw", "classic"])
def test_auto_game_runs_to_the_end(variant, tmp_log):
    settings = Settings(model="fake", ruleset=variant, auto=True, seed=11, talk_rounds=1, log_dir=tmp_log)
    engine, events = run(settings)
    names = kinds(events)
    assert names[0] == "Setup"
    assert "Prompt" not in names
    assert names.count("Speech") == 5
    assert "VotesRevealed" in names and "Reveal" in names and names[-1] == "GameOver"
    assert engine.table.phase == PHASE_DONE
    saved = store.read(engine.log.json_path)
    assert saved["status"] == store.STATUS_FINISHED
    assert saved["outcome"]["headline"] == engine.outcome.headline
    # 全イベントは JSON にできる
    for e in events:
        e.to_dict()


def test_gm_calls_every_role_and_tells_the_human_privately(tmp_log):
    settings = Settings(model="fake", ruleset="onuw", seed=5, talk_rounds=1, log_dir=tmp_log,
                        ruleset_options={"human_role": "占い師"})
    chosen = {}

    def responder(p: ev.Prompt):
        if p.kind == "step":
            chosen["options"] = p.options
            return "中央1と中央2"
        if p.kind == "speech":
            return ""
        return p.options[0]

    engine, events = run(settings, responder)
    narrations = [e.text for e in events if isinstance(e, ev.Narration)]
    assert any("人狼は目を開けて" in t for t in narrations)
    assert any("怪盗は目を開けて" in t for t in narrations)
    private = [e for e in events if isinstance(e, ev.PrivateInfo)]
    assert private and "中央1" in private[0].lines[0]
    assert any("中央" in o for o in chosen["options"])
    human = engine.table.human.name
    assert engine.table.fact(human, "seer") is not None


def test_the_second_werewolf_is_told_who_their_partner_is(tmp_log):
    """顔合わせの事実は行動者ひとりのものではない。2 人目の人狼が人間でも届く。"""
    settings = Settings(model="fake", ruleset="onuw", seed=3, talk_rounds=1, log_dir=tmp_log,
                        ruleset_options={"human_role": "人狼"})
    engine, events = run(settings, lambda p: p.options[0] if p.options and not p.free_text else "")
    table = engine.table
    human = table.human.name
    partner = next(n for n in table.names if n != human and table.dealt[n] == "werewolf")
    assert table.names.index(partner) < table.names.index(human)  # 人間は 2 人目の人狼
    mine = [line for e in events if isinstance(e, ev.PrivateInfo) and e.player == human for line in e.lines]
    assert f"仲間の人狼は {partner} だ。" in mine
    assert f"仲間の人狼は {human} だ。" not in mine  # 相方の事実は相方のもの
    text = engine.log.text_path.read_text(encoding="utf-8")
    assert f"({human} だけが知る) 仲間の人狼は {partner} だ。" in text
    assert f"({partner} だけが知る) 仲間の人狼は {human} だ。" in text


def test_everyone_speaks_in_seat_order_and_human_turn_is_recorded(tmp_log):
    settings = Settings(model="fake", ruleset="onuw", seed=2, talk_rounds=2, log_dir=tmp_log,
                        ruleset_options={"human_role": "村人"})
    answers = iter(["私は村人です。Cさん、夜に何を見ましたか。", ""])

    def responder(p: ev.Prompt):
        if p.kind == "speech":
            return next(answers)
        return p.options[0]

    engine, events = run(settings, responder)
    table = engine.table
    human = table.human.name
    assert [u.speaker for u in table.transcript] == [*table.names, *table.names]
    mine = [u for u in table.transcript if u.speaker == human]
    assert mine[0].claim is not None and mine[0].claim.role == "村人"
    assert mine[0].addressed == ("C",) if human != "C" else True
    assert mine[1].text == "（無言）"
    assert "Note" not in kinds(events)
    assert table.ballots[human] in table.others(human)


def test_resume_continues_from_saved_state(tmp_log):
    settings = Settings(model="fake", ruleset="onuw", seed=7, talk_rounds=2, log_dir=tmp_log,
                        ruleset_options={"human_role": "怪盗"})
    engine = Engine(settings, client=FakeClient(settings))
    gen = engine.run()
    send = None
    speech_prompts = 0
    while True:
        e = gen.send(send)
        send = None
        if isinstance(e, ev.Prompt):
            if e.kind == "speech":
                speech_prompts += 1
                if speech_prompts == 2:  # 2 周目の自分の番で中断する
                    break
                send = "私は怪盗です。"
            else:
                send = e.options[0]
    gen.close()
    said = len(engine.table.transcript)
    saved = store.open_game(tmp_log, engine.game_id)

    engine2 = Engine(Settings(model="fake", log_dir=tmp_log), client=FakeClient(settings), resume=saved)
    events = list(drive(engine2, lambda p: p.options[0] if p.options and not p.free_text else ""))
    assert engine2.rules.id == "onuw" and engine2.settings.seed == 7
    replayed = [e for e in events if isinstance(e, ev.Speech) and e.replayed]
    assert len(replayed) == said
    assert any(isinstance(e, ev.Resumed) for e in events)
    assert engine2.table.dealt == engine.table.dealt
    assert engine2.table.phase == PHASE_DONE
    with pytest.raises(store.IncompatibleSave):
        store.open_game(tmp_log, engine.game_id)  # 終了した対局は再開できない


def test_unknown_variant_is_rejected(tmp_log):
    with pytest.raises(ValueError):
        Engine(Settings(model="fake", ruleset="nope", log_dir=tmp_log), client=FakeClient())
