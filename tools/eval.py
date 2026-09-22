#!/usr/bin/env python3
"""対局を自動で回し、保存された記録から遊びとしての質を数える。

測るのは「日本語が崩れていないか」ではなく「ゲームとして成立しているか」:

* 陣営ごとの勝率と、処刑なしで終わった割合
* 票の集中度（最多票の割合。1.0 なら全員が同じ相手を指した）
* 発言のうち、主張として記録できたものの割合
* 言い直し・代替に落ちた回数と所要時間

使い方::

    python tools/eval.py --games 10 --variant onuw --model qwen3.8:27b --out eval_onuw.json
    python tools/eval.py --score log/game            # 保存済みの記録だけを採点
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zinro.config import Settings  # noqa: E402
from zinro.core import store  # noqa: E402
from zinro.core.engine import Engine, drive  # noqa: E402
from zinro.rules import DEFAULT_RULESET, RULESETS  # noqa: E402


def score(payloads: list[dict]) -> dict[str, object]:
    by_variant: dict[str, list[dict]] = {}
    for p in payloads:
        if p.get("status") != store.STATUS_FINISHED:
            continue
        by_variant.setdefault((p.get("settings") or {}).get("ruleset", "?"), []).append(p)

    report: dict[str, object] = {}
    for variant, games in by_variant.items():
        headlines = Counter(g["outcome"]["headline"] for g in games)
        no_exec = sum(1 for g in games if not (g.get("resolution") or {}).get("eliminated"))
        concentration: list[float] = []
        claimed = total = 0
        seconds: list[float] = []
        retries = fallbacks = calls = 0
        for g in games:
            table = g["table"]
            ballots = table.get("runoff_ballots") or table.get("ballots") or {}
            if ballots:
                top = Counter(ballots.values()).most_common(1)[0][1]
                concentration.append(top / len(ballots))
            for u in table.get("transcript", []):
                total += 1
                claimed += u.get("claim") is not None
            usage = g.get("usage") or {}
            seconds.append(float(usage.get("total_seconds", 0)))
            retries += int(usage.get("retries", 0))
            fallbacks += int(usage.get("fallbacks", 0))
            calls += int(usage.get("calls", 0))
        report[variant] = {
            "games": len(games),
            "outcomes": dict(headlines),
            "no_execution_rate": round(no_exec / len(games), 3),
            "vote_concentration_mean": round(statistics.mean(concentration), 3) if concentration else None,
            "claimed_utterance_rate": round(claimed / total, 3) if total else None,
            "utterances_per_game": round(total / len(games), 1),
            "llm_calls_per_game": round(calls / len(games), 1),
            "retries": retries,
            "fallbacks": fallbacks,
            "seconds_per_game_mean": round(statistics.mean(seconds), 1) if seconds else None,
        }
    return report


def run_games(args: argparse.Namespace) -> list[dict]:
    out_dir = Path(args.log_dir)
    payloads = []
    for i in range(args.games):
        settings = Settings(
            model=args.model,
            provider=args.provider,
            base_url=args.base_url or Settings().base_url,
            ruleset=args.variant,
            talk_rounds=args.rounds,
            auto=True,
            seed=(args.seed + i) if args.seed is not None else None,
            log_dir=out_dir,
        )
        started = time.monotonic()
        engine = Engine(settings)
        for _ in drive(engine, lambda p: ""):
            pass
        payload = store.read(engine.log.json_path) if engine.log else None
        if payload:
            payloads.append(payload)
        print(f"[{i + 1}/{args.games}] {engine.outcome.headline if engine.outcome else '?'} "
              f"({time.monotonic() - started:.0f} s)", file=sys.stderr)
    return payloads


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--games", type=int, default=0, help="自動対局の数（0 なら採点のみ）")
    parser.add_argument("--variant", choices=list(RULESETS), default=DEFAULT_RULESET)
    parser.add_argument("--model", default=Settings().model)
    parser.add_argument("--provider", default=Settings().provider)
    parser.add_argument("--base-url")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--log-dir", default="log/eval")
    parser.add_argument("--score", metavar="DIR", help="この下の保存記録を採点する")
    parser.add_argument("--out", metavar="FILE", help="結果の JSON を書き出す")
    args = parser.parse_args(argv)

    payloads: list[dict] = []
    if args.games:
        payloads += run_games(args)
    if args.score:
        for path in sorted(Path(args.score).rglob("*.json")):
            payload = store.read(path)
            if payload and payload.get("schema") == store.SCHEMA_VERSION:
                payloads.append(payload)
    if not payloads:
        print("採点する対局がありません。", file=sys.stderr)
        return 1
    report = score(payloads)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
