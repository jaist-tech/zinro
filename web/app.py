"""Gradio による Web UI。

旧 ``gui.py`` は ``run.py`` を subprocess で起動し、stdout を 1 秒ごとに
ポーリングして正規表現でフェーズを推測していた。問題は 3 つあった。

* ``python3 run.py``（``-u`` なし）はパイプ越しに stdout がブロック
  バッファされる。実測で 16 分間ログが 0 バイト = 画面が永久に空白。
* 「いま発言を求めているのか投票を求めているのか」を UI が知る術がなく、
  投票フェーズと質問フェーズの入力を案内できなかった。
* ``share=True`` が固定で、起動ごとに公開トンネルが開いていた。
* Gradio 5/6 で削除された引数（``bubble_full_width`` など）を使っており、
  そもそも現行 Gradio では起動しなかった。

ここではエンジンをプロセス内で駆動する。``Session.pending`` が
``Prompt`` を保持しているので、入力欄は常に正しい形で提示できる。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import gradio as gr

from zinro import events as ev
from zinro import store
from zinro.config import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    PROVIDER_OLLAMA,
    PROVIDER_OPENAI,
    Settings,
)
from zinro.llm import LLMError, make_client
from zinro.roles import Role
from zinro.session import Session
from zinro.strategy import StrategyIndex

ROOT = Path(__file__).resolve().parents[1]
#: 索引は不変なので全セッションで共有する。
INDEX = StrategyIndex(ROOT)

#: 描画を間引く間隔。トークンごとに再描画すると UI が重くなる。
REDRAW_INTERVAL = 0.12

IDLE_STATUS = "▶ 「ゲーム開始」を押してください。"


def discover_models() -> list[str]:
    try:
        models = make_client(Settings()).available_models()
    except LLMError:
        return [DEFAULT_MODEL]
    return models or [DEFAULT_MODEL]


def _paint(session: Session | None, status: str | None = None):
    """セッションの状態を各コンポーネントの値に変換する。"""
    if session is None:
        return (
            [],
            "",
            "",
            "",
            "**待機中**",
            "",
            gr.update(visible=False),
            gr.update(visible=False, choices=[], value=None),
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(choices=[], value=None),
            status or IDLE_STATUS,
        )

    view = session.view
    choices = session.awaiting_choice
    targets = session.question_targets
    return (
        list(view.messages),
        view.system_text,
        view.rules,
        view.role_card,
        f"**{view.phase}**",
        view.result,
        # 行の可視性と Radio の選択肢は別のコンポーネントなので、
        # 別々の update に分ける。Row に choices を渡すと
        # ``Row.__init__() got an unexpected keyword argument 'choices'`` になる。
        gr.update(visible=session.awaiting_text),
        # 質問フェーズだけ、相手を選ぶドロップダウンと終了ボタンを出す。
        gr.update(
            visible=targets is not None,
            choices=targets or [],
            value=(targets[0] if targets else None),
        ),
        gr.update(visible=targets is not None),
        gr.update(visible=choices is not None),
        gr.update(
            choices=choices or [],
            value=(choices[0] if choices else None),
        ),
        status if status is not None else session.prompt_message,
    )


def _pump(session: Session, stream):
    """イベントを流しながら、間引いた頻度で UI を更新する。"""
    last = 0.0
    try:
        for event in stream:
            now = time.monotonic()
            if isinstance(event, ev.SpeechDelta) and now - last < REDRAW_INTERVAL:
                continue
            last = now
            yield _paint(session)
    except LLMError as exc:
        yield _paint(session, status=f"⛔ {exc}")
        return
    yield _paint(session)


# ---------------------------------------------------------------- 履歴
HISTORY_HEADERS = ["日時", "場の役職", "あなた", "結果", "状態"]
NO_SELECTION = "左の一覧から対局を選んでください。"


def _rows(summaries: list[store.GameSummary]) -> list[list[str]]:
    rows = []
    for s in summaries:
        stamp = s.started_at.replace("T", " ")[5:16] if s.started_at else "?"
        rows.append(
            [
                stamp,
                "".join(s.roles_in_play),
                s.human_role or "—",
                s.outcome_label or "—",
                s.progress_label,
            ]
        )
    return rows


def load_history():
    """一覧を読み直す。一覧・対応表・詳細・続行ボタンを返す。"""
    summaries = store.list_games(ROOT / "log")
    return (
        _rows(summaries),
        [s.id for s in summaries],
        NO_SELECTION,
        gr.update(interactive=False),
        "",
    )


def select_history(ids, evt: gr.SelectData):
    """行を選んだら全文を出し、未完了なら続行ボタンを有効にする。"""
    row = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
    if not ids or row is None or row >= len(ids):
        return NO_SELECTION, gr.update(interactive=False), ""
    ident = ids[row]
    try:
        payload = store.load(ROOT / "log", ident)
    except (FileNotFoundError, store.IncompatibleSave) as exc:
        return f"⛔ {exc}", gr.update(interactive=False), ""
    resumable = payload["status"] == store.STATUS_IN_PROGRESS
    return store.describe(payload), gr.update(interactive=resumable), ident


# ---------------------------------------------------------------- ハンドラ
def start_game(model, provider, base_url, rounds, seed_text, my_role_name, disclose_names, state):
    if state is not None and not state.done:
        state.cancel()

    disclose = {role: False for role in Role}
    for name in disclose_names or []:
        disclose[Role.parse(name)] = True

    seed = None
    text = (seed_text or "").strip()
    if text:
        try:
            seed = int(text)
        except ValueError:
            yield None, *_paint(None, status="⛔ シードは整数で入力してください。")
            return

    human_role = None
    if my_role_name and my_role_name != "おまかせ":
        human_role = Role.parse(my_role_name)

    settings = Settings(
        model=model or DEFAULT_MODEL,
        base_url=base_url or DEFAULT_OLLAMA_URL,
        provider=provider or PROVIDER_OLLAMA,
        say_rounds=int(rounds),
        seed=seed,
        auto=False,
        disclose=disclose,
        human_role=human_role,
        log_dir=ROOT / "log",
    )
    session = Session(settings, index=INDEX, root=str(ROOT))
    for painted in _pump(session, session.pump()):
        yield session, *painted


def resume_game(ident, model, provider, base_url, state):
    """履歴で選んだ未完了の対局を続きから始める。"""
    if not ident:
        yield state, *_paint(state, status="続ける対局が選ばれていません。"), gr.update()
        return
    if state is not None and not state.done:
        state.cancel()
    try:
        saved = store.open_game(ROOT / "log", ident)
    except (FileNotFoundError, store.IncompatibleSave) as exc:
        yield None, *_paint(None, status=f"⛔ {exc}"), gr.update()
        return

    cfg = saved.payload.get("settings") or {}
    settings = Settings(
        model=model or cfg.get("model") or DEFAULT_MODEL,
        base_url=base_url or DEFAULT_OLLAMA_URL,
        provider=provider or PROVIDER_OLLAMA,
        say_rounds=cfg.get("say_rounds", 2),
        seed=cfg.get("seed"),
        auto=False,
        log_dir=ROOT / "log",
    )
    session = Session(settings, index=INDEX, root=str(ROOT), resume=saved)
    for painted in _pump(session, session.pump()):
        yield session, *painted, gr.Tabs(selected="play")


def submit_text(text, target, state):
    if state is None or state.done or not state.awaiting_text:
        yield state, *_paint(state, status="いまは入力を受け付けていません。")
        return
    payload = text or ""
    if state.question_targets is not None:
        # エンジンは「A: 質問」の 1 行を受け取る。利用者に書式を
        # 覚えさせず、選んだ相手から組み立てる。
        body = payload.strip()
        payload = f"{target}: {body}" if body and target else "done"
    for painted in _pump(state, state.reply(payload)):
        yield state, *painted


def end_questions(state):
    """質問フェーズを終える。"""
    if state is None or state.done or state.question_targets is None:
        yield state, *_paint(state, status="いまは質問フェーズではありません。")
        return
    for painted in _pump(state, state.reply("done")):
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
            # ---------------------------------------------- 対局
            with gr.Tab("対局", id="play"):
                with gr.Accordion("対局設定", open=True):
                    with gr.Row():
                        model = gr.Dropdown(
                            models,
                            value=models[0],
                            label="モデル",
                            allow_custom_value=True,
                            scale=3,
                        )
                        provider = gr.Dropdown(
                            [PROVIDER_OLLAMA, PROVIDER_OPENAI],
                            value=PROVIDER_OLLAMA,
                            label="プロバイダ",
                            scale=1,
                        )
                        base_url = gr.Textbox(
                            DEFAULT_OLLAMA_URL,
                            label="接続先（openai は /v1 まで）",
                            scale=2,
                        )
                        rounds = gr.Slider(
                            1, 4, value=2, step=1, label="発言の周回数", scale=2
                        )
                        seed = gr.Textbox(
                            "", label="シード（任意・再現用）", placeholder="42", scale=1
                        )
                    with gr.Row():
                        my_role = gr.Dropdown(
                            ["おまかせ", *(r.jp for r in Role)],
                            value="おまかせ",
                            label="あなたの役職（選ぶとその役職は必ず場に出ます）",
                            scale=2,
                        )
                    disclose = gr.CheckboxGroup(
                        [role.jp for role in Role if role is not Role.MAYOR],
                        label="難易度: 持ち主を教えてもらう役職（場に出す役職の指定ではありません）",
                    )
                    with gr.Row():
                        start_btn = gr.Button("▶ ゲーム開始", variant="primary", scale=2)
                        stop_btn = gr.Button("⏹ 終了", scale=1)

                with gr.Row():
                    with gr.Column(scale=3):
                        phase = gr.Markdown("**待機中**", elem_id="phase")
                        chat = gr.Chatbot(label="議論", height=520, show_label=False)
                        status = gr.Markdown(IDLE_STATUS)
                        with gr.Row(visible=False) as text_row:
                            q_target = gr.Dropdown(
                                [],
                                show_label=False,
                                visible=False,
                                container=False,
                                scale=1,
                            )
                            textbox = gr.Textbox(
                                show_label=False,
                                placeholder="発言・質問を入力して Enter",
                                scale=5,
                                autofocus=True,
                            )
                            send_btn = gr.Button("送信", variant="primary", scale=1)
                            end_q_btn = gr.Button(
                                "質問を終える", visible=False, scale=1
                            )
                        with gr.Row(visible=False) as choice_row:
                            choices = gr.Radio([], show_label=False, scale=4)
                            choose_btn = gr.Button("決定", variant="primary", scale=1)
                    with gr.Column(scale=2):
                        with gr.Accordion("📖 この対局のルール", open=True):
                            rules = gr.Markdown(
                                "対局を開始すると、この対局に実際に効くルールが"
                                "ここに出ます。"
                            )
                        rolecard = gr.Markdown("")
                        result = gr.Markdown("")
                        syslog = gr.Textbox(
                            label="システムログ",
                            lines=22,
                            max_lines=22,
                            interactive=False,
                            elem_id="syslog",
                        )

            # ---------------------------------------------- 履歴
            with gr.Tab("履歴", id="history") as history_tab:
                gr.Markdown(
                    "過去の対局を振り返れます。**進行中**の対局は選んで続きから遊べます。"
                )
                with gr.Row():
                    with gr.Column(scale=2):
                        refresh_btn = gr.Button("🔄 更新")
                        table = gr.Dataframe(
                            headers=HISTORY_HEADERS,
                            datatype=["str"] * len(HISTORY_HEADERS),
                            interactive=False,
                            wrap=True,
                        )
                        resume_btn = gr.Button(
                            "▶ この対局を続ける",
                            variant="primary",
                            interactive=False,
                        )
                    with gr.Column(scale=3):
                        detail = gr.Markdown(NO_SELECTION)

        # ``_paint`` の戻り値の順番に対応させる。
        outputs = [
            session,
            chat,
            syslog,
            rules,
            rolecard,
            phase,
            result,
            text_row,
            q_target,
            end_q_btn,
            choice_row,
            choices,
            status,
        ]
        history_outputs = [table, history_ids, detail, resume_btn, selected_id]

        start_btn.click(
            start_game,
            inputs=[model, provider, base_url, rounds, seed, my_role, disclose, session],
            outputs=outputs,
        )
        stop_btn.click(stop_game, inputs=[session], outputs=outputs)

        send_btn.click(
            submit_text, inputs=[textbox, q_target, session], outputs=outputs
        ).then(lambda: "", outputs=[textbox])
        textbox.submit(
            submit_text, inputs=[textbox, q_target, session], outputs=outputs
        ).then(lambda: "", outputs=[textbox])
        end_q_btn.click(end_questions, inputs=[session], outputs=outputs).then(
            lambda: "", outputs=[textbox]
        )
        choose_btn.click(submit_choice, inputs=[choices, session], outputs=outputs)

        # 履歴タブを開くたびに読み直す。対局を終えた直後でも最新が出る。
        demo.load(load_history, outputs=history_outputs)
        history_tab.select(load_history, outputs=history_outputs)
        refresh_btn.click(load_history, outputs=history_outputs)
        table.select(
            select_history,
            inputs=[history_ids],
            outputs=[detail, resume_btn, selected_id],
        )
        resume_btn.click(
            resume_game,
            inputs=[selected_id, model, provider, base_url, session],
            outputs=[*outputs, tabs],
        )

    # ``_paint`` の戻り値が、この順番のコンポーネントに正しく対応しているかを
    # テストから検査できるようにする。順番がずれると Gradio は
    # ``Row.__init__() got an unexpected keyword argument 'choices'`` のような
    # 実行時エラーになり、ブラウザを開くまで気づけない。
    demo.zinro_outputs = outputs
    demo.zinro_history_outputs = history_outputs
    return demo


def main() -> None:
    demo = build()
    demo.queue(default_concurrency_limit=4).launch(
        css=CSS,
        server_name=os.environ.get("ZINRO_HOST", "0.0.0.0"),
        server_port=int(os.environ.get("ZINRO_PORT", "7860")),
        # 旧 gui.py は share=True 固定で、起動ごとに公開トンネルを開いていた。
        share=os.environ.get("ZINRO_SHARE", "0") == "1",
        show_error=True,
    )


if __name__ == "__main__":
    main()
