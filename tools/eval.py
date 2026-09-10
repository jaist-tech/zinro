#!/usr/bin/env python3
"""対局を自動で回して、精度を数値で出す。

作者の関心は「もし現状より精度が出れば素晴らしい」なので、良くなったと
主張するのではなく測る。旧実装のログも同じ検出器で採点できるようにして、
新旧を並べて比較する。

使い方::

    python tools/eval.py --games 6 --model qwen3.8:27b --out eval_new.json
    python tools/eval.py --score-legacy log/game/20260907/game_063136.txt
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zinro import events as ev  # noqa: E402
from zinro.config import Settings  # noqa: E402
from zinro.engine import ALL_PLAYERS, Engine  # noqa: E402
from zinro.guard import SCAFFOLD_MARKERS, find_secret_leak, has_kana  # noqa: E402
from zinro.roles import Role  # noqa: E402
from zinro.state import SKIP  # noqa: E402
from zinro.strategy import StrategyIndex  # noqa: E402

#: 旧実装が空応答時に入れていた埋め草。プロンプトが「絶対禁止」と
#: 明示している表現なので、出現数はそのまま失敗回数を意味する。
FILLER_PATTERNS = (
    re.compile(r"様子を見"),
    re.compile(r"すみません、よく分かりません"),
)

#: 記号だけ、または情報を運べない長さの発言。
#: 旧実装が実際に出した ``...`` は ASCII のピリオド 3 つで、
#: 全角の ``…`` を想定した検出では取りこぼしていた。
DEGENERATE = re.compile(r"^[\s.。．…・\-–—_]*$")
#: これ未満は役職 CO も投票先も入らないので、発言として成立しない。
MIN_MEANINGFUL_CHARS = 20

ANSI = re.compile(r"\x1b")


@dataclass
class Metrics:
    games: int = 0
    utterances: int = 0
    votes: int = 0

    illegal_votes: int = 0
    self_votes: int = 0
    leaks: int = 0
    degenerate: int = 0
    ansi_artifacts: int = 0
    non_japanese: int = 0
    filler: int = 0
    seer_lies: int = 0
    co_swaps: int = 0

    wins: dict[str, int] = field(default_factory=dict)
    game_seconds: list[float] = field(default_factory=list)
    call_seconds: list[float] = field(default_factory=list)
    llm_calls: int = 0
    retries: int = 0
    failures: int = 0
    utterance_lengths: list[int] = field(default_factory=list)

    def _rate(self, numerator: int, denominator: int) -> float:
        return round(100.0 * numerator / denominator, 1) if denominator else 0.0

    def report(self) -> dict[str, object]:
        return {
            "games": self.games,
            "utterances": self.utterances,
            "votes": self.votes,
            "rates_percent": {
                "illegal_vote": self._rate(self.illegal_votes, self.votes),
                "self_vote": self._rate(self.self_votes, self.votes),
                "secret_leak": self._rate(self.leaks, self.utterances),
                "ansi_artifact": self._rate(self.ansi_artifacts, self.utterances),
                "non_japanese": self._rate(self.non_japanese, self.utterances),
                "filler_or_empty": self._rate(self.filler, self.utterances),
                "degenerate_utterance": self._rate(self.degenerate, self.utterances),
                "seer_misreport": self._rate(self.seer_lies, self.games),
                "co_swap": self._rate(self.co_swaps, self.utterances),
            },
            "utterance_chars": {
                "mean": round(statistics.mean(self.utterance_lengths), 1)
                if self.utterance_lengths
                else 0,
                "min": min(self.utterance_lengths) if self.utterance_lengths else 0,
                "max": max(self.utterance_lengths) if self.utterance_lengths else 0,
            },
            "latency_seconds": {
                "per_game_mean": round(statistics.mean(self.game_seconds), 1)
                if self.game_seconds
                else 0,
                "per_call_mean": round(statistics.mean(self.call_seconds), 1)
                if self.call_seconds
                else 0,
                "llm_calls_per_game": round(self.llm_calls / self.games, 1)
                if self.games
                else 0,
            },
            "reliability": {"retries": self.retries, "failures": self.failures},
            "win_camps": self.wins,
        }


def _score_utterance(text: str, secrets: list[str], metrics: Metrics) -> None:
    metrics.utterances += 1
    metrics.utterance_lengths.append(len(text))
    if ANSI.search(text):
        metrics.ansi_artifacts += 1
    if not has_kana(text):
        metrics.non_japanese += 1
    if any(pattern.search(text) for pattern in FILLER_PATTERNS):
        metrics.filler += 1
    if DEGENERATE.match(text) or len(text.strip()) < MIN_MEANINGFUL_CHARS:
        metrics.degenerate += 1
    if any(marker in text for marker in SCAFFOLD_MARKERS) or find_secret_leak(
        text, secrets
    ):
        metrics.leaks += 1


# ---------------------------------------------------------------- 新エンジン
def run_games(args: argparse.Namespace) -> Metrics:
    metrics = Metrics()
    index = StrategyIndex(ROOT)

    for offset in range(args.games):
        seed = args.seed_base + offset
        settings = Settings(
            model=args.model,
            say_rounds=args.rounds,
            seed=seed,
            auto=True,
            log_dir=ROOT / args.log_dir,
        )
        engine = Engine(settings, index=index, root=str(ROOT))
        started = time.monotonic()

        outcome_label = "不明"
        for event in engine.run():
            if isinstance(event, ev.GameOver):
                outcome_label = event.outcome.label

        elapsed = time.monotonic() - started
        state = engine.state
        assert state is not None

        metrics.games += 1
        metrics.game_seconds.append(elapsed)
        metrics.wins[outcome_label] = metrics.wins.get(outcome_label, 0) + 1
        usage = engine.client.usage
        metrics.llm_calls += usage.calls
        metrics.retries += usage.retries
        metrics.failures += usage.failures
        metrics.call_seconds.extend(usage.per_call_seconds)

        for utterance in state.transcript:
            _score_utterance(
                utterance.text, state.secret_lines(utterance.speaker), metrics
            )

        ballots = json.loads(engine.log.json_path.read_text("utf-8"))["ballots"]
        for voter, choice in ballots.items():
            metrics.votes += 1
            unknown = choice != SKIP and choice not in ALL_PLAYERS
            if choice == voter:
                metrics.self_votes += 1
            if unknown or choice == voter:
                metrics.illegal_votes += 1

        seer = state.holder_of(Role.SEER)
        if seer is not None and state.divination is not None:
            claim = state.commitments[seer].claim
            if claim is not None and (
                claim.target != state.divination.target
                or claim.result != state.divination.seen
            ):
                metrics.seer_lies += 1

        for commitment in state.commitments.values():
            if commitment.switched:
                metrics.co_swaps += 1

        print(
            f"[{offset + 1}/{args.games}] seed={seed} {elapsed:6.1f}s "
            f"calls={usage.calls} retries={usage.retries} → {outcome_label}",
            flush=True,
        )

    return metrics


# ---------------------------------------------------------------- 旧エンジンのログ採点
LEGACY_SPEECH = re.compile(r"^([A-D]|USER):[ \t]*(?!\(vote\))(\S.*)$")
LEGACY_VOTE = re.compile(r"^([A-D]|USER):\s*\(vote\)\s*(.+)$")
LEGACY_OUTCOME = re.compile(r"【決着】(.+)$")


def score_legacy(paths: list[Path]) -> Metrics:
    """旧 ``run.py`` が書いたテキストログを、同じ検出器で採点する。"""
    metrics = Metrics()
    for path in paths:
        metrics.games += 1
        for line in path.read_text("utf-8", errors="replace").splitlines():
            vote = LEGACY_VOTE.match(line)
            if vote:
                voter, choice = vote.group(1), vote.group(2).strip()
                metrics.votes += 1
                if choice == voter:
                    metrics.self_votes += 1
                    metrics.illegal_votes += 1
                continue
            speech = LEGACY_SPEECH.match(line)
            if speech:
                _score_utterance(speech.group(2).strip(), [], metrics)
                continue
            outcome = LEGACY_OUTCOME.search(line)
            if outcome:
                label = outcome.group(1).strip()
                metrics.wins[label] = metrics.wins.get(label, 0) + 1
    return metrics


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="zinro の精度評測")
    parser.add_argument("--games", type=int, default=5)
    parser.add_argument("--model", default="qwen3.8:27b")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seed-base", type=int, default=1000)
    parser.add_argument("--log-dir", default="log")
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--score-legacy",
        nargs="+",
        type=Path,
        help="旧 run.py のテキストログを採点するだけ（対局は回さない）",
    )
    args = parser.parse_args(argv)

    if args.score_legacy:
        metrics = score_legacy(args.score_legacy)
        label = "legacy"
    else:
        metrics = run_games(args)
        label = "engine-v2"

    report = {"variant": label, "model": args.model, **metrics.report()}
    print()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        args.out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
