from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zinro.core.table import Seat, Table  # noqa: E402


def make_table(rules, cards: dict[str, str], center=(), human: str | None = None) -> Table:
    """役職 id を直接指定して卓を組む。``cards`` の順が座席順。"""
    seats = tuple(Seat(n, "human" if n == human else "npc") for n in cards)
    return Table(ruleset=rules.id, seats=seats, dealt=dict(cards), center_dealt=tuple(center))


@pytest.fixture
def rng():
    return random.Random(0)


@pytest.fixture
def tmp_log(tmp_path):
    return tmp_path / "log"
