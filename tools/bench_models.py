#!/usr/bin/env python3
"""モデル・量子化の候補を、実際のゲーム負荷で比較する。

合成ベンチではなく本番と同じ 2 種類の呼び出しを測る。

* **決定**: JSON Schema 強制の構造化出力（``agent.decide``）
* **台詞**: 150〜200 字の日本語生成（``agent.speak``）

DGX Spark (GB10) はメモリ帯域律速なので、量子化の選択が
そのままレイテンシに出る。NVFP4 は Blackwell のネイティブ 4bit 形式、
MTP は投機的デコードなので、同じ 27B でも速度が変わりうる。

使い方::

    python tools/bench_models.py --models qwen3.8:27b qwen3.8:27b-nvfp4 --repeat 3
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zinro.agent import Npc  # noqa: E402
from zinro.config import Settings  # noqa: E402
from zinro.decision import decision_schema  # noqa: E402
from zinro.guard import inspect as guard_inspect  # noqa: E402
from zinro.llm import OllamaClient, OllamaError  # noqa: E402
from zinro.roles import Role  # noqa: E402
from zinro.state import Divination, GameState, Utterance  # noqa: E402
from zinro.strategy import StrategyIndex  # noqa: E402

PLAYERS = ("A", "B", "C", "D", "USER")
COMBO = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)


def make_state() -> GameState:
    """2 巡目の途中という、最もコンテキストが厚い局面を作る。"""
    state = GameState(
        players=PLAYERS,
        roles={
            "A": Role.WEREWOLF,
            "B": Role.SEER,
            "C": Role.HUNTER,
            "D": Role.VILLAGER,
            "USER": Role.MAYOR,
        },
        human="USER",
        selected_roles=COMBO,
        divination=Divination("B", "A", Role.WEREWOLF.jp),
    )
    lines = [
        ("A", "私は村人です。今のところ誰が怪しいとも言い切れませんが、議論を進めたいです。"),
        ("B", "私は占い師です。Aさんを占って人狼でした。Aさんに投票してください。"),
        ("C", "私は狩人です。Bさんの占い結果を信じます。Aさんが人狼だと考えます。"),
        ("D", "私は村人です。Bさんの黒出しは具体的なので信頼できると思います。"),
        ("USER", "Bさんの発言が一貫していると感じます。Aさんの態度は曖昧です。"),
    ]
    for speaker, text in lines:
        state.record(Utterance(round=1, speaker=speaker, text=text))
    state.commitments["B"].note_co(Role.SEER.jp)
    from zinro.state import Claim

    state.commitments["B"].claim = Claim("A", Role.WEREWOLF.jp)
    state.commitments["C"].note_co(Role.HUNTER.jp)
    state.commitments["A"].note_co(Role.VILLAGER.jp)
    state.commitments["D"].note_co(Role.VILLAGER.jp)
    return state


def bench(model: str, repeat: int, index: StrategyIndex) -> dict:
    settings = Settings(model=model, seed=7)
    client = OllamaClient(settings)
    npc = Npc(client, settings, index, random.Random(0))
    state = make_state()

    result: dict[str, object] = {"model": model}

    try:
        client.preflight()
    except OllamaError as exc:
        return {"model": model, "error": str(exc)}

    # ロードを含めない
    warm_start = time.monotonic()
    try:
        client.chat("あなたは日本語で答えます。", "「はい」と一言返してください。")
    except OllamaError as exc:
        return {"model": model, "error": str(exc)}
    result["load_seconds"] = round(time.monotonic() - warm_start, 1)

    # ---- 決定（JSON Schema） ----
    schema = decision_schema(state, "A")
    decide_times, decide_ok = [], 0
    for i in range(repeat):
        start = time.monotonic()
        try:
            payload = client.chat_json(
                npc._system(state, "A"),
                "この局面でのあなたの方針を JSON で答えてください。",
                schema,
                seed_offset=i,
            )
            if payload.get("vote"):
                decide_ok += 1
        except OllamaError:
            pass
        decide_times.append(time.monotonic() - start)

    # ---- 台詞 ----
    decision = npc.decide(state, "A", 2)
    speak_times, samples, clean = [], [], 0
    for _ in range(repeat):
        start = time.monotonic()
        text = npc.speak(state, "A", decision)
        speak_times.append(time.monotonic() - start)
        samples.append(text)
        if guard_inspect(text, secrets=state.secret_lines("A"), min_chars=30) is None:
            clean += 1

    usage = client.usage
    result.update(
        {
            "decide_seconds_mean": round(statistics.mean(decide_times), 1),
            "decide_schema_ok": f"{decide_ok}/{repeat}",
            "speak_seconds_mean": round(statistics.mean(speak_times), 1),
            "speak_clean": f"{clean}/{repeat}",
            "tokens_per_second": round(
                usage.eval_tokens / usage.total_seconds if usage.total_seconds else 0, 1
            ),
            "mean_utterance_chars": round(
                statistics.mean(len(s) for s in samples), 1
            ),
            "estimated_game_seconds": round(
                (statistics.mean(decide_times) + statistics.mean(speak_times)) * 10
                + statistics.mean(decide_times) * 6,
                0,
            ),
            "sample": samples[0],
        }
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="モデル候補の実負荷比較")
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    index = StrategyIndex(ROOT)
    rows = []
    for model in args.models:
        print(f"=== {model} ===", flush=True)
        row = bench(model, args.repeat, index)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False, indent=2), flush=True)

    print("\n=== まとめ ===")
    header = (
        f"{'model':<26} {'decide s':>9} {'speak s':>8} {'tok/s':>7} "
        f"{'字数':>5} {'一局(推定)':>10} {'schema':>7} {'clean':>6}"
    )
    print(header)
    for row in rows:
        if "error" in row:
            print(f"{row['model']:<26} ERROR: {row['error'][:60]}")
            continue
        print(
            f"{row['model']:<26} {row['decide_seconds_mean']:>9} "
            f"{row['speak_seconds_mean']:>8} {row['tokens_per_second']:>7} "
            f"{row['mean_utterance_chars']:>5} {row['estimated_game_seconds']:>10} "
            f"{row['decide_schema_ok']:>7} {row['speak_clean']:>6}"
        )

    if args.out:
        args.out.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
