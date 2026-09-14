"""Gradio による Web UI（開発・確認用）。

エンジンをプロセス内で駆動する。``Session.pending`` が ``Prompt`` を
保持しているので、入力欄は常に正しい形で提示できる。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import gradio as gr

from zinro.config import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    PROVIDER_OLLAMA,
    PROVIDER_CUSTOM,
    Settings,
)
from zinro.core import events as ev
from zinro.core import store
from zinro.core.session import Session
from zinro.llm import LLMError, make_client
from zinro.rules import DEFAULT_RULESET, RULESETS
from zinro.rules.onuw import DECK_PRESETS, DEFAULT_DECK

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "log"
REDRAW_INTERVAL = 0.12
IDLE_STATUS = "▶ 「ゲーム開始」を押してください。"
ANY_ROLE = "おまかせ"
#: OpenAI 互換で使える接続先。手元の vLLM と Gemini を候補に出す。
VLLM_URL = "http://127.0.0.1:8000/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODEL = "gemini-3.5-flash-lite"
CUSTOM_URLS = [("vLLM（このマシン）", VLLM_URL), ("Gemini", GEMINI_URL)]


def _list_models(provider: str, base_url: str, api_key: str) -> list[str]:
    """接続先が返すモデル一覧。届かなければ空。"""
    try:
        settings = Settings(provider=provider, base_url=base_url, api_key=(api_key or "").strip() or None, timeout=3)
        return make_client(settings).available_models()
    except LLMError:
        return []


def _provider_changed(provider: str, base_url: str, api_key: str):
    """プロバイダを切り替えたら、接続先とモデルをそれらしく差し替える。

    カスタムなら手元の vLLM を先に叩き、動いていればそれを、なければ Gemini を出す。
    """
    if provider == PROVIDER_CUSTOM:
        models = _list_models(provider, VLLM_URL, api_key)
        if models:
            return gr.update(value=VLLM_URL), gr.update(choices=models, value=models[0])
        return gr.update(value=GEMINI_URL), gr.update(choices=[GEMINI_MODEL], value=GEMINI_MODEL)
    models = _list_models(provider, DEFAULT_OLLAMA_URL, "") or [DEFAULT_MODEL]
    chosen = DEFAULT_MODEL if DEFAULT_MODEL in models else models[0]
    return gr.update(value=DEFAULT_OLLAMA_URL), gr.update(choices=models, value=chosen)


def _base_url_changed(provider: str, base_url: str, api_key: str, current: str):
    """接続先を変えたら、そこにあるモデルを一覧に入れる。届かなければ今の値のまま。"""
    models = _list_models(provider, base_url, api_key)
    if not models:
        return gr.update()
    return gr.update(choices=models, value=current if current in models else models[0])


def discover_models() -> list[str]:
    try:
        models = make_client(Settings()).available_models()
    except LLMError:
        return [DEFAULT_MODEL]
    return models or [DEFAULT_MODEL]


def role_names(variant: str) -> list[str]:
    cls = RULESETS.get(variant) or RULESETS[DEFAULT_RULESET]
    return [ANY_ROLE, *(spec.name for spec in cls.roles.values())]


def all_role_names() -> dict[str, str]:
    names: dict[str, str] = {}
    for cls in RULESETS.values():
        names.update({rid: spec.name for rid, spec in cls.roles.items()})
    return names


def _paint(session: Session | None, status: str | None = None):
    if session is None:
        return (
            [], "", "", "", "**待機中**", "",
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(choices=[], value=None),
            status or IDLE_STATUS,
        )
    view = session.view
    choices = session.awaiting_choice
    return (
        list(view.messages),
        view.system_text,
        view.rules,
        view.role_card,
        f"**{view.phase}**" + (f"　｜　あなたは **{view.human}**" if view.human else ""),
        view.result,
        gr.update(visible=session.awaiting_text),
        gr.update(visible=choices is not None),
        gr.update(choices=choices or [], value=(choices[0] if choices else None)),
        status if status is not None else session.prompt_message,
    )


def _pump(session: Session, stream):
    last = 0.0
    try:
        for event in stream:
            now = time.monotonic()
            if isinstance(event, ev.SpeechDelta) and now - last < REDRAW_INTERVAL:
                continue
            last = now
            yield _paint(session)
    except (LLMError, ValueError) as exc:
        yield _paint(session, status=f"⛔ {exc}")
        return
    yield _paint(session)


# ---------------------------------------------------------------- 履歴
HISTORY_HEADERS = ["日時", "変種", "あなた", "結果", "状態"]
NO_SELECTION = "左の一覧から対局を選んでください。"


def load_history():
    summaries = store.list_games(LOG_DIR, all_role_names())
    rows = [
        [
            (s.started_at.replace("T", " ")[5:16] if s.started_at else "?"),
            s.ruleset,
            s.human_role or "—",
            s.outcome or "—",
            s.progress_label,
        ]
        for s in summaries
    ]
    return rows, [s.id for s in summaries], NO_SELECTION, gr.update(interactive=False), ""


def select_history(ids, evt: gr.SelectData):
    row = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
    if not ids or row is None or row >= len(ids):
        return NO_SELECTION, gr.update(interactive=False), ""
    ident = ids[row]
    try:
        payload = store.load(LOG_DIR, ident)
    except (FileNotFoundError, store.IncompatibleSave) as exc:
        return f"⛔ {exc}", gr.update(interactive=False), ""
    resumable = payload["status"] == store.STATUS_IN_PROGRESS
    return store.describe(payload, all_role_names()), gr.update(interactive=resumable), ident


# ---------------------------------------------------------------- ハンドラ
def start_game(model, provider, base_url, api_key, variant, deck, rounds, seed_text, my_role, state):
    if state is not None and not state.done:
        state.cancel()
    seed = None
    text = (seed_text or "").strip()
    if text:
        try:
            seed = int(text)
        except ValueError:
            yield None, *_paint(None, status="⛔ シードは整数で入力してください。")
            return
    options = {}
    if my_role and my_role != ANY_ROLE:
        options["human_role"] = my_role
    if variant == "onuw" and deck:
        options["deck"] = deck
    settings = Settings(
        model=model or DEFAULT_MODEL,
        base_url=base_url or DEFAULT_OLLAMA_URL,
        provider=provider or PROVIDER_OLLAMA,
        api_key=(api_key or "").strip() or None,
        ruleset=variant or DEFAULT_RULESET,
        ruleset_options=options,
        talk_rounds=int(rounds),
        seed=seed,
        log_dir=LOG_DIR,
    )
    try:
        session = Session(settings)
    except ValueError as exc:
        yield None, *_paint(None, status=f"⛔ {exc}")
        return
    for painted in _pump(session, session.pump()):
        yield session, *painted


def resume_game(ident, model, provider, base_url, api_key, state):
    if not ident:
        yield state, *_paint(state, status="続ける対局が選ばれていません。"), gr.update()
        return
    if state is not None and not state.done:
        state.cancel()
    try:
        saved = store.open_game(LOG_DIR, ident)
    except (FileNotFoundError, store.IncompatibleSave) as exc:
        yield None, *_paint(None, status=f"⛔ {exc}"), gr.update()
        return
    cfg = saved.payload.get("settings") or {}
    settings = Settings(
        model=model or cfg.get("model") or DEFAULT_MODEL,
        base_url=base_url or DEFAULT_OLLAMA_URL,
        provider=provider or PROVIDER_OLLAMA,
        api_key=(api_key or "").strip() or None,
        log_dir=LOG_DIR,
    )
    session = Session(settings, resume=saved)
    for painted in _pump(session, session.pump()):
        yield session, *painted, gr.Tabs(selected="play")


def submit_text(text, state):
    if state is None or state.done or not state.awaiting_text:
        yield state, *_paint(state, status="いまは入力を受け付けていません。")
        return
    for painted in _pump(state, state.reply(text or "")):
        yield state, *painted


def submit_choice(choice, state):
    if state is None or state.done or state.awaiting_choice is None:
        yield state, *_paint(state, status="いまは選択を受け付けていません。")
        return
    for painted in _pump(state, state.reply(choice or "")):
        yield state, *painted


def stop_game(state):
    if state is not None and not state.done:
        state.cancel()
    return None, *_paint(None, status="🛑 対局を終了しました。")


# ---------------------------------------------------------------- 画面
CSS = """
#syslog textarea { font-family: ui-monospace, SFMono-Regular, monospace; font-size: 12px; }
#phase { text-align: center; }
"""


def build() -> gr.Blocks:
    models = discover_models()
    with gr.Blocks(title="LLM 駆動ワンナイト人狼") as demo:
        session = gr.State(None)
        history_ids = gr.State([])
        selected_id = gr.State("")

        gr.Markdown("# 🐺 LLM 駆動ワンナイト人狼")
        with gr.Tabs() as tabs:
            with gr.Tab("対局", id="play"):
                with gr.Accordion("対局設定", open=True):
                    with gr.Row():
                        model = gr.Dropdown(models, value=models[0], label="モデル", allow_custom_value=True, scale=3)
                        provider = gr.Dropdown(
                            [("Ollama（ローカル）", PROVIDER_OLLAMA), ("カスタム API（OpenAI 互換・Gemini など）", PROVIDER_CUSTOM)],
                            value=PROVIDER_OLLAMA, label="プロバイダ", scale=2,
                        )
                        base_url = gr.Dropdown(
                            [("Ollama（このマシン）", DEFAULT_OLLAMA_URL), *CUSTOM_URLS],
                            value=DEFAULT_OLLAMA_URL, allow_custom_value=True, label="接続先", scale=3,
                        )
                        api_key = gr.Textbox("", label="API キー（カスタム API のとき。空なら環境変数 ZINRO_API_KEY）", type="password", scale=2)
                    with gr.Row():
                        variant = gr.Dropdown(
                            [(cls.title, name) for name, cls in RULESETS.items()],
                            value=DEFAULT_RULESET, label="変種", scale=2,
                        )
                        deck = gr.Dropdown(
                            [(f"{name}（{spec}）", spec) for name, spec in DECK_PRESETS.items()],
                            value=DEFAULT_DECK, allow_custom_value=True,
                            label="山札（役職と枚数。5 人なら 7 枚、余り 2 枚が中央）", scale=3,
                        )
                        my_role = gr.Dropdown(role_names(DEFAULT_RULESET), value=ANY_ROLE, label="あなたのカード（選ぶと必ず配られます）", scale=2)
                        rounds = gr.Slider(1, 4, value=2, step=1, label="話し合いの周回数", scale=2)
                        seed = gr.Textbox("", label="シード（任意）", placeholder="42", scale=1)
                    with gr.Row():
                        start_btn = gr.Button("▶ ゲーム開始", variant="primary", scale=2)
                        stop_btn = gr.Button("⏹ 終了", scale=1)

                with gr.Row():
                    with gr.Column(scale=3):
                        phase = gr.Markdown("**待機中**", elem_id="phase")
                        chat = gr.Chatbot(label="卓", height=520, show_label=False)
                        status = gr.Markdown(IDLE_STATUS)
                        with gr.Row(visible=False) as text_row:
                            textbox = gr.Textbox(show_label=False, placeholder="あなたの番です。発言を入力して Enter（空なら無言）", scale=5, autofocus=True)
                            send_btn = gr.Button("発言", variant="primary", scale=1)
                        with gr.Row(visible=False) as choice_row:
                            choices = gr.Radio([], show_label=False, scale=4)
                            choose_btn = gr.Button("決定", variant="primary", scale=1)
                    with gr.Column(scale=2):
                        with gr.Accordion("📖 この対局のルール", open=True):
                            rules = gr.Markdown("対局を開始すると、この対局に効くルールがここに出ます。")
                        rolecard = gr.Markdown("")
                        result = gr.Markdown("")
                        syslog = gr.Textbox(label="進行ログ", lines=22, max_lines=22, interactive=False, elem_id="syslog")

            with gr.Tab("履歴", id="history") as history_tab:
                gr.Markdown("過去の対局を振り返れます。**進行中**の対局は選んで続きから遊べます。")
                with gr.Row():
                    with gr.Column(scale=2):
                        refresh_btn = gr.Button("🔄 更新")
                        table = gr.Dataframe(headers=HISTORY_HEADERS, datatype=["str"] * len(HISTORY_HEADERS), interactive=False, wrap=True)
                        resume_btn = gr.Button("▶ この対局を続ける", variant="primary", interactive=False)
                    with gr.Column(scale=3):
                        detail = gr.Markdown(NO_SELECTION)

        outputs = [session, chat, syslog, rules, rolecard, phase, result, text_row, choice_row, choices, status]
        history_outputs = [table, history_ids, detail, resume_btn, selected_id]

        variant.change(lambda v: gr.update(choices=role_names(v), value=ANY_ROLE), inputs=[variant], outputs=[my_role])
        provider.change(_provider_changed, inputs=[provider, base_url, api_key], outputs=[base_url, model])
        base_url.change(_base_url_changed, inputs=[provider, base_url, api_key, model], outputs=[model])
        start_btn.click(start_game, inputs=[model, provider, base_url, api_key, variant, deck, rounds, seed, my_role, session], outputs=outputs)
        stop_btn.click(stop_game, inputs=[session], outputs=outputs)
        send_btn.click(submit_text, inputs=[textbox, session], outputs=outputs).then(lambda: "", outputs=[textbox])
        textbox.submit(submit_text, inputs=[textbox, session], outputs=outputs).then(lambda: "", outputs=[textbox])
        choose_btn.click(submit_choice, inputs=[choices, session], outputs=outputs)

        demo.load(load_history, outputs=history_outputs)
        history_tab.select(load_history, outputs=history_outputs)
        refresh_btn.click(load_history, outputs=history_outputs)
        table.select(select_history, inputs=[history_ids], outputs=[detail, resume_btn, selected_id])
        resume_btn.click(resume_game, inputs=[selected_id, model, provider, base_url, api_key, session], outputs=[*outputs, tabs])

    demo.zinro_outputs = outputs
    demo.zinro_history_outputs = history_outputs
    return demo


def main() -> None:
    demo = build()
    demo.queue(default_concurrency_limit=4).launch(
        css=CSS,
        server_name=os.environ.get("ZINRO_HOST", "0.0.0.0"),
        server_port=int(os.environ.get("ZINRO_PORT", "7860")),
        share=os.environ.get("ZINRO_SHARE", "0") == "1",
        show_error=True,
    )


if __name__ == "__main__":
    main()
