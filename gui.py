import gradio as gr
import subprocess
import threading
import queue
import re

RUN_CMD = ["python3", "-u", "run.py"]

class GameRunner:
    def __init__(self):
        self.process = None
        self.output_queue = queue.Queue()
        self.running = False
        self.phase = "system"

    def start(self):
        if self.running:
            return "⚠️ すでに実行中です。"
        self.process = subprocess.Popen(
            RUN_CMD,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        threading.Thread(target=self._reader_thread, daemon=True).start()
        self.running = True
        self.phase = "system"
        return "🟢 ゲームを開始しました。"

    def _reader_thread(self):
        for line in self.process.stdout:
            self.output_queue.put(line)
        self.running = False

    def send(self, text):
        if not self.running:
            return "⚠️ ゲームが実行されていません。"
        self.process.stdin.write(text.strip() + "\n")
        self.process.stdin.flush()

    def read_output(self):
        lines = []
        while not self.output_queue.empty():
            lines.append(self.output_queue.get_nowait())
        return "".join(lines)

    def stop(self):
        if self.running:
            self.process.terminate()
            self.running = False
            return "🛑 ゲームを終了しました。"
        return "⚠️ 実行中のゲームはありません。"


runner = GameRunner()

# ---------------- コールバック関数 ----------------
def start_game():
    msg = runner.start()
    return msg, [], ""

def send_input(user_text, chat_history, system_log):
    if not user_text.strip():
        return chat_history, system_log, ""
    runner.send(user_text)
    if runner.phase == "talk":
        chat_history.append({"role":"user","content":user_text})
    else:
        system_log += f"\n> USER: {user_text}"
    return chat_history, system_log, ""

def refresh_output(chat_history, system_log):
    new_output = runner.read_output()
    if not new_output:
        return chat_history, system_log

    for line in new_output.splitlines():
        text = line.strip()
        if not text:
            continue

        # --- フェーズ切り替え検出 ---
        if re.search(r"=== 昼 ===|=== 発言 Round", text):
            runner.phase = "talk"
            system_log += f"\n{text}"
            continue
        elif re.search(r"=== 投票|=== 結果|=== ゲーム終了|=== 種明かし ===", text):
            runner.phase = "system"
            system_log += f"\n{text}"
            continue

        # --- 発言 or システムメッセージ ---
        if runner.phase == "talk" and re.match(r"^(A|B|C|D|USER):", text):
            m = re.match(r"^([A-D]|USER):\s*(.+)$", text)
            if m:
                spk, msg = m.groups()
                icons = {"A": "🧠", "B": "🐺", "C": "🦉", "D": "🧙", "USER": "🙋"}
                chat_history.append({"role":"assistant","content":f"**{spk} {icons.get(spk,'')}** {msg}"})
            else:
                chat_history.append({"role":"assistant","content":f"📜 SYSTEM {text}"})
        else:
            system_log += "\n" + text

    return chat_history, system_log

def stop_game():
    msg = runner.stop()
    return msg, [], ""

# ---------------- GUI構成 ----------------
with gr.Blocks(title="ワンナイト人狼 (横並び操作ボタン版)") as demo:
    gr.Markdown("## 🐺 LLM駆動ワンナイト人狼")

    # メインの二列レイアウト
    with gr.Row():
        # 💬 左：チャットウィンドウ
        with gr.Column(scale=13):
            gr.Markdown("### 💬 発言フェーズ（チャット表示）")
            chat_history = gr.Chatbot(
                label=None,
                height=600,
            )

        # 📜 右：システムログ＋入力欄
        with gr.Column(scale=10):
            gr.Markdown("### 📜 システムログ")
            system_log = gr.Textbox(
                label=None,
                lines=12,
                interactive=False,
                show_label=False,
                elem_id="system-window"
            )

            gr.Markdown("### 💭 あなたの発言")
            with gr.Row():
                user_box = gr.Textbox(
                    label=None,
                    placeholder="発言を入力...",
                    scale=4,
                )
                send_btn = gr.Button("送信", scale=1)

    # ✅ 下部に操作ボタンとステータスを横一列に配置
    gr.Markdown("---")
    with gr.Row(equal_height=True):
        start_btn = gr.Button("▶ ゲーム開始", scale=1)
        stop_btn = gr.Button("⏹ 終了", scale=1)
        status = gr.Textbox(
            label=None,
            placeholder="ステータスがここに表示されます",
            interactive=False,
            lines=1,
            max_lines=1,
            scale=4,
        )

    # 🎛 イベント接続
    start_btn.click(start_game, outputs=[status, chat_history, system_log])
    send_btn.click(
        send_input,
        inputs=[user_box, chat_history, system_log],
        outputs=[chat_history, system_log, user_box],
    )
    stop_btn.click(stop_game, outputs=[status, chat_history, system_log])

    # ⏱ 自動更新
    timer = gr.Timer(1.0)
    timer.tick(refresh_output, inputs=[chat_history, system_log], outputs=[chat_history, system_log])

    # カスタムCSSで右カラムを固定幅に
    demo.css = """
    #system-column {
        width: 400px !important;
        min-width: 400px !important;
        max-width: 400px !important;
    }
    #system-window {
        min-height: 280px !important;
        max-height: 450px !important;
        overflow-y: auto !important;
        box-sizing: border-box !important;
    }
    #chat-window {
        font-family: monospace;
        white-space: pre-wrap;
        background-color: #f7f7f7;
        border-radius: 10px;
        padding: 8px;
        height: 600px !important;
    }
    """
demo.launch(server_name="0.0.0.0", server_port=7860, share=False)