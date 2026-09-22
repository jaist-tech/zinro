"""変種の登録簿。"""

from __future__ import annotations

from typing import Any

from ..core.ruleset import Ruleset
from .classic import ClassicRuleset
from .onuw import OneNightRuleset

RULESETS: dict[str, type[Ruleset]] = {
    OneNightRuleset.id: OneNightRuleset,
    ClassicRuleset.id: ClassicRuleset,
}

DEFAULT_RULESET = OneNightRuleset.id


def make_ruleset(name: str, options: dict[str, Any] | None = None) -> Ruleset:
    try:
        cls = RULESETS[name]
    except KeyError:
        raise ValueError(
            f"未知の変種: {name!r}（使えるのは {', '.join(RULESETS)}）"
        ) from None
    return cls(options)
