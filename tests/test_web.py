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
