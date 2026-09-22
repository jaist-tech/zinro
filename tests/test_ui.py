"""CLI・セッション・Gradio の配線。"""

from __future__ import annotations

import pytest

from fake_llm import FakeClient
from zinro import cli
from zinro.config import Settings
from zinro.core import events as ev
from zinro.core.engine import Engine, drive
from zinro.core.session import Session


def test_parse_options_types():
    assert cli.parse_options(["roles=人狼,占い師,狩人,村人", "center=2", "guarantee_wolf=false", "human_role=怪盗"]) == {
        "roles": ["人狼", "占い師", "狩人", "村人"],
        "center": 2,
        "guarantee_wolf": False,
        "human_role": "怪盗",
    }
    with pytest.raises(SystemExit):
        cli.parse_options(["broken"])


def test_settings_from_args():
    args = cli.build_parser().parse_args(["--variant", "classic", "--my-role", "占い師", "--rounds", "3", "--seed", "3"])
    settings = cli.settings_from_args(args)
    assert settings.ruleset == "classic" and settings.talk_rounds == 3 and settings.seed == 3
    assert settings.ruleset_options == {"human_role": "占い師"}
    with pytest.raises(SystemExit):
        cli.settings_from_args(cli.build_parser().parse_args(["--auto", "--my-role", "占い師"]))


def test_cli_renders_every_event(tmp_log, capsys):
    settings = Settings(model="fake", ruleset="onuw", auto=True, seed=2, talk_rounds=1, log_dir=tmp_log)
    engine = Engine(settings, client=FakeClient(settings))
    for event in drive(engine, lambda p: ""):
        cli.render(event)
    out = capsys.readouterr().out
    assert "GM:" in out and "種明かし" in out and engine.outcome.headline in out


def test_session_view_follows_prompts(tmp_log):
    settings = Settings(model="fake", ruleset="onuw", seed=6, talk_rounds=1, log_dir=tmp_log,
                        ruleset_options={"human_role": "占い師"})
    session = Session(settings, client=FakeClient(settings))
    list(session.pump())
    assert session.pending is not None and session.pending.kind == "step"
    assert session.awaiting_choice and not session.awaiting_text
    assert "カード: 占い師" in session.view.role_card and "あなたは" in session.view.role_card

    list(session.reply(session.pending.options[0]))
    assert session.pending.kind == "speech" and session.awaiting_text
    assert "夜に知ったこと" in session.view.role_card
    assert any("GM:" in m["content"] for m in session.view.messages)

    while not session.done:
        pending = session.pending
        if pending.kind == "speech":
            list(session.reply(""))
        else:
            list(session.reply(pending.options[0]))
    assert session.view.finished and session.view.result
    assert session.view.phase == "終了"


def test_cancel_while_the_engine_is_running_stops_at_the_next_break(tmp_log):
    """停止ボタンは進行中にも押される。generator の実行中でも落ちず、次の区切りで降りる。"""
    settings = Settings(model="fake", ruleset="onuw", seed=6, talk_rounds=1, log_dir=tmp_log,
                        ruleset_options={"human_role": "占い師"})

    class StopMidway(FakeClient):
        def chat(self, *args, **kw):  # エンジンの奥＝generator の実行中に停止が来る
            session.cancel()
            return super().chat(*args, **kw)

    session = Session(settings, client=StopMidway(settings))
    events = list(session.pump())
    while session.pending is not None and not session.done:
        pending = session.pending
        events += list(session.reply("" if pending.free_text else pending.options[0]))
    assert events and session.done and session.pending is None
    assert not session.view.finished  # 決着したのではなく、途中で降りた
    assert list(session.pump()) == []
    session.cancel()  # 二度目も静かに済む


def test_gradio_wiring():
    gr = pytest.importorskip("gradio")
    import web.app as app

    demo = app.build()
    assert len(demo.zinro_outputs) == len(app._paint(None)) + 1  # 先頭は session の State
    assert app.role_names("classic")[0] == app.ANY_ROLE and "村長" in app.role_names("classic")
    assert "怪盗" in app.role_names("onuw")


def test_custom_provider_disables_thinking_and_drops_rejected_fields():
    from zinro.llm import LLMError, OpenAIClient

    client = OpenAIClient(Settings(provider="custom", base_url="http://x/v1", model="m", seed=1, api_key="k"))
    body = client._body("s", "u", temperature=0.5, num_predict=10, schema=None, stream=False, seed_offset=0)
    assert body["chat_template_kwargs"] == {"enable_thinking": False} and body["seed"] == 1
    assert client._drop_unknown_field(LLMError('HTTP 400: Invalid JSON payload received. Unknown name "seed": Cannot find field.'))
    body = client._body("s", "u", temperature=0.5, num_predict=10, schema=None, stream=False, seed_offset=0)
    assert "seed" not in body
    thinking = OpenAIClient(Settings(provider="custom", base_url="http://x/v1", model="m", think=True, api_key="k"))
    assert "chat_template_kwargs" not in thinking._body("s", "u", temperature=0.5, num_predict=10, schema=None, stream=False, seed_offset=0)
