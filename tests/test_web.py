"""Web UI の配線テスト。

``_paint`` の戻り値は ``outputs`` のコンポーネント列と位置で対応する。
ずれていても Python 側では何も起きず、Gradio が値をコンポーネントに
適用する瞬間に初めて落ちる。実際に

    Row.__init__() got an unexpected keyword argument 'choices'

が出た。Radio の ``choices`` を、それを包む Row に送っていたため。
ハンドラを直接呼ぶだけのテストでは戻り値の dict を見るだけなので
この種の不整合は捕まえられない。ここでは各 update のキーが
対象コンポーネントの引数として実在するかを検査する。
"""

from __future__ import annotations

import inspect

import pytest

gr = pytest.importorskip("gradio")

from tests.conftest import ROOT  # noqa: E402
from tests.test_engine import ScriptedClient  # noqa: E402
from zinro.config import Settings  # noqa: E402
from zinro.roles import Role  # noqa: E402
from zinro.session import Session  # noqa: E402
from zinro.strategy import StrategyIndex  # noqa: E402
from web.app import _paint  # noqa: E402


@pytest.fixture(scope="module")
def index_fixture():
    return StrategyIndex(ROOT)


@pytest.fixture(scope="module")
def outputs():
    from web.app import build

    return build().zinro_outputs


def accepted_kwargs(component) -> set[str]:
    params = inspect.signature(type(component).__init__).parameters
    return {name for name in params if name not in {"self", "args", "kwargs"}}


def check(outputs, painted) -> None:
    """``_paint`` の各値が、対応するコンポーネントに適用できるか検査する。"""
    # outputs の先頭は gr.State（セッション本体）で、_paint の戻り値には含まれない。
    components = outputs[1:]
    assert len(painted) == len(components), (
        f"_paint は {len(painted)} 個返すが outputs は {len(components)} 個"
    )
    for component, value in zip(components, painted):
        if not (isinstance(value, dict) and value.get("__type__") == "update"):
            continue
        allowed = accepted_kwargs(component)
        for key in value:
            if key == "__type__":
                continue
            assert key in allowed, (
                f"{type(component).__name__} は {key!r} を受け付けない"
                f"（{type(component).__name__}.__init__ に無い）"
            )


def test_the_blank_state_matches_its_components(outputs):
    check(outputs, _paint(None))


def test_the_error_state_matches_its_components(outputs):
    check(outputs, _paint(None, status="⛔ 何かがおかしい"))


@pytest.fixture
def session(tmp_path):
    settings = Settings(
        model="scripted",
        auto=False,
        seed=1,
        say_rounds=1,
        fixed_roles=(Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER),
        log_dir=tmp_path,
    )
    index = StrategyIndex(ROOT)
    session = Session(settings, index=index, root=str(ROOT))
    session.engine.client = ScriptedClient()
    session.engine.npc.client = session.engine.client
    return session


def test_every_prompt_kind_paints_a_valid_update(outputs, session):
    """対局を最後まで進め、出てくる全ての入力待ち状態を検査する。

    選択式（投票・占い先）と自由入力（発言・質問）で
    可視性と選択肢の送り先が変わるため、両方を通す。
    """
    seen: set[str] = set()

    for _ in session.pump():
        pass
    check(outputs, _paint(session))

    guard = 0
    while not session.done and guard < 60:
        guard += 1
        prompt = session.pending
        assert prompt is not None
        seen.add(prompt.kind)
        check(outputs, _paint(session))

        if prompt.kind == "question":
            answer = "done"
        elif prompt.kind == "speech":
            answer = "私は村人です。Aさんが怪しいと考えています。"
        else:
            answer = prompt.options[0]
        for _ in session.reply(answer):
            pass

    check(outputs, _paint(session))
    assert session.done
    # 少なくとも発言・質問・投票の 3 種類は通っているはず。
    assert {"speech", "question", "vote"} <= seen, seen


def test_a_choice_prompt_sends_choices_to_the_radio_not_the_row(outputs, session):
    """実際に落ちた組み合わせを名指しで固定する。"""
    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        if session.awaiting_choice is not None:
            painted = _paint(session)
            components = outputs[1:]
            radios = [
                value
                for component, value in zip(components, painted)
                if isinstance(component, gr.Radio)
                and isinstance(value, dict)
            ]
            rows = [
                value
                for component, value in zip(components, painted)
                if isinstance(component, gr.Row) and isinstance(value, dict)
            ]
            assert radios, "Radio に届く update が無い"
            assert any("choices" in value for value in radios)
            assert not any("choices" in value for value in rows)
            return
        prompt = session.pending
        answer = (
            "done"
            if prompt.kind == "question"
            else ("私は村人です。" if prompt.kind == "speech" else prompt.options[0])
        )
        for _ in session.reply(answer):
            pass
    pytest.fail("選択式の入力待ちが一度も出なかった")


# ---------------------------------------------------------------- 吹き出しの重複
def test_the_human_speech_appears_exactly_once(session):
    """``Session.reply`` とエンジンの ``ev.Speech`` が二重に吹き出しを作っていた。

    人間の手番には ``SpeechStart`` が出ないので ``_settle_live`` は
    差し替え先を見つけられず、``_bubble`` に落ちて 2 つ目を足していた。
    """
    my_line = "私は村人です。Aさんの発言が曖昧で気になります。"
    said = 0

    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        prompt = session.pending
        if prompt.kind == "speech":
            answer = my_line
            said += 1
        elif prompt.kind == "question":
            answer = "done"
        else:
            answer = prompt.options[0]
        for _ in session.reply(answer):
            pass

    assert said >= 1
    hits = [m for m in session.view.messages if my_line in m["content"]]
    assert len(hits) == said, (
        f"発言 {said} 回に対して吹き出しが {len(hits)} 個"
    )


def test_the_human_question_still_shows_up(session):
    """質問は ``ev.Answer`` が回答者しか載せないので、消えてはいけない。"""
    question = "A: あなたの役職は何ですか？"
    asked = False

    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        prompt = session.pending
        if prompt.kind == "question" and not asked:
            answer = question
            asked = True
        elif prompt.kind == "question":
            answer = "done"
        elif prompt.kind == "speech":
            answer = "私は村人です。"
        else:
            answer = prompt.options[0]
        for _ in session.reply(answer):
            pass

    assert asked
    hits = [m for m in session.view.messages if question in m["content"]]
    assert len(hits) == 1, f"質問の吹き出しが {len(hits)} 個"


def test_the_terminator_does_not_become_a_bubble(session):
    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        prompt = session.pending
        answer = (
            "done"
            if prompt.kind == "question"
            else ("私は村人です。" if prompt.kind == "speech" else prompt.options[0])
        )
        for _ in session.reply(answer):
            pass
    assert not [m for m in session.view.messages if m["content"].strip().endswith("done")]


# ---------------------------------------------------------------- 履歴タブ
def test_history_outputs_match_their_components(tmp_path, monkeypatch):
    """一覧・対応表・詳細・続行ボタン・選択 ID の 5 つが揃っているか。"""
    import web.app as app

    monkeypatch.setattr(app, "ROOT", tmp_path)
    rows, ids, detail, button, selected = app.load_history()
    components = app.build().zinro_history_outputs
    assert len(components) == 5
    assert isinstance(rows, list) and isinstance(ids, list)
    assert isinstance(detail, str)
    assert isinstance(button, dict) and button.get("__type__") == "update"
    assert "interactive" in button
    assert selected == ""


def test_history_lists_saved_games(tmp_path, monkeypatch, index_fixture):
    import web.app as app
    from tests.test_store import make_settings, run_partial
    from zinro.engine import Engine

    monkeypatch.setattr(app, "ROOT", tmp_path)
    settings = make_settings(tmp_path / "log")
    engine = Engine(
        settings, client=ScriptedClient(), index=index_fixture, root=str(ROOT)
    )
    run_partial(engine, 3)

    rows, ids, _, _, _ = app.load_history()
    assert len(rows) == 1 and len(ids) == 1
    assert "進行中" in rows[0][-1]


def test_selecting_an_unfinished_game_enables_resume(
    tmp_path, monkeypatch, index_fixture
):
    import web.app as app
    from tests.test_store import make_settings, run_partial
    from zinro.engine import Engine

    monkeypatch.setattr(app, "ROOT", tmp_path)
    settings = make_settings(tmp_path / "log")
    engine = Engine(
        settings, client=ScriptedClient(), index=index_fixture, root=str(ROOT)
    )
    run_partial(engine, 3)
    _, ids, _, _, _ = app.load_history()

    class Selected:
        index = [0, 0]

    detail, button, ident = app.select_history(ids, Selected())
    assert button["interactive"] is True
    assert ident == ids[0]
    assert "この対局はまだ進行中です" in detail


def test_selecting_a_finished_game_keeps_resume_disabled(
    tmp_path, monkeypatch, index_fixture
):
    import web.app as app
    from tests.test_store import make_settings
    from zinro.engine import Engine

    monkeypatch.setattr(app, "ROOT", tmp_path)
    settings = make_settings(tmp_path / "log")
    engine = Engine(
        settings, client=ScriptedClient(), index=index_fixture, root=str(ROOT)
    )
    list(engine.run())
    _, ids, _, _, _ = app.load_history()

    class Selected:
        index = [0, 0]

    detail, button, _ = app.select_history(ids, Selected())
    assert button["interactive"] is False
    assert "勝者" in detail


def test_selecting_nothing_is_harmless(tmp_path, monkeypatch):
    import web.app as app

    monkeypatch.setattr(app, "ROOT", tmp_path)

    class Selected:
        index = [5, 0]

    detail, button, ident = app.select_history([], Selected())
    assert button["interactive"] is False
    assert ident == ""


# ---------------------------------------------------------------- 質問フェーズの UI
def test_the_question_phase_offers_a_target_dropdown(outputs, session):
    """以前は Prompt が options を持っていたのに UI に出ず、

    利用者が「A: 質問」と手で打つしかなかった。
    """
    import gradio as gr

    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        if session.pending.kind == "question":
            targets = session.question_targets
            assert targets, "質問の相手候補が空"
            assert set(targets) <= set(session.engine.state.players)
            assert session.engine.state.human not in targets

            painted = _paint(session)
            dropdowns = [
                value
                for component, value in zip(outputs[1:], painted)
                if isinstance(component, gr.Dropdown) and isinstance(value, dict)
            ]
            assert any(
                value.get("visible") and value.get("choices") == targets
                for value in dropdowns
            ), "相手選択のドロップダウンが出ていない"
            return
        prompt = session.pending
        answer = (
            "私は村人です。"
            if prompt.kind == "speech"
            else prompt.options[0]
        )
        for _ in session.reply(answer):
            pass
    pytest.fail("質問フェーズに到達しなかった")


def test_the_dropdown_is_hidden_outside_the_question_phase(outputs, session):
    import gradio as gr

    for _ in session.pump():
        pass
    assert session.pending is not None
    if session.pending.kind == "question":
        pytest.skip("最初の入力待ちが質問だった")
    assert session.question_targets is None
    painted = _paint(session)
    for component, value in zip(outputs[1:], painted):
        if isinstance(component, gr.Dropdown) and isinstance(value, dict):
            assert not value.get("visible")


def test_submit_text_composes_the_question_from_the_dropdown(session):
    """UI は相手と本文を別々に受け取り、エンジンには 1 行にして渡す。"""
    from web.app import submit_text

    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        if session.pending.kind == "question":
            target = session.question_targets[0]
            list(submit_text("あなたの役職は何ですか？", target, session))
            asked = session.engine.state.questions
            assert asked, "質問が届いていない"
            assert asked[-1][0] == target
            assert asked[-1][1] == "あなたの役職は何ですか？"
            return
        prompt = session.pending
        answer = (
            "私は村人です。" if prompt.kind == "speech" else prompt.options[0]
        )
        for _ in session.reply(answer):
            pass
    pytest.fail("質問フェーズに到達しなかった")


def test_an_empty_question_ends_the_phase(session):
    from web.app import submit_text

    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        if session.pending.kind == "question":
            list(submit_text("   ", session.question_targets[0], session))
            # 質問フェーズを抜けて投票に進んでいるはず。
            assert session.done or session.pending.kind in {"vote", "runoff", "hunter"}
            return
        prompt = session.pending
        answer = (
            "私は村人です。" if prompt.kind == "speech" else prompt.options[0]
        )
        for _ in session.reply(answer):
            pass
    pytest.fail("質問フェーズに到達しなかった")


def test_the_end_button_leaves_the_question_phase(session):
    from web.app import end_questions

    for _ in session.pump():
        pass
    while not session.done and session.pending is not None:
        if session.pending.kind == "question":
            list(end_questions(session))
            assert session.done or session.pending.kind in {"vote", "runoff", "hunter"}
            return
        prompt = session.pending
        answer = (
            "私は村人です。" if prompt.kind == "speech" else prompt.options[0]
        )
        for _ in session.reply(answer):
            pass
    pytest.fail("質問フェーズに到達しなかった")
