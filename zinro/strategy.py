"""``combos_4`` 戦略コーパスの読み込み（classic 変種専用）。

コーパスは 2 層になっている。

* ``_base_guides/<役職>.md`` — その役職の、組み合わせに依存しない立ち回り
* ``combos_4/<組合せ>/<役職>.md`` — この組み合わせ固有の戦術

読み込みはこの 2 つを連結するだけで、本文には手を加えない。
ディレクトリ名・ファイル名の役職表記（「占い」「独裁」など）は
呼び出し側がトークンとして渡す。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

COMBOS_DIRNAME = "combos_4"
BASE_GUIDES_DIRNAME = "_base_guides"

#: リポジトリのルート。カレントディレクトリに依存せずコーパスを見つけるための既定値。
DEFAULT_ROOT = Path(__file__).resolve().parents[1]

_CODE_BLOCK = re.compile(r"```(.*?)```", re.S)


@lru_cache(maxsize=512)
def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:  # pragma: no cover - 環境依存
        return ""


def split_examples(raw: str) -> tuple[str, list[str]]:
    """本文と、``` で囲まれた発言例を分ける。発言例は口調の参考に使う。"""
    if not raw:
        return "", []
    examples = [m.group(1).strip() for m in _CODE_BLOCK.finditer(raw)]
    body = re.sub(r"\n{3,}", "\n\n", _CODE_BLOCK.sub("", raw)).strip()
    return body, examples


class Guide:
    """1 役職ぶんの指針。役職共通の層と組み合わせ固有の層を持つ。"""

    __slots__ = ("base", "combo", "examples")

    def __init__(self, base: str, combo: str, examples: list[str]) -> None:
        self.base = base
        self.combo = combo
        self.examples = examples

    def tactics_brief(self, max_chars: int = 1800) -> str:
        """予算を超える場合は共通の層から削る。組み合わせ側が局面に直結するため。"""
        combo = self.combo
        if len(combo) >= max_chars:
            return _clip(combo, max_chars)
        if not self.base:
            return combo
        room = max_chars - len(combo) - 2
        base = _clip(self.base, room) if room > 200 else ""
        return "\n\n".join(p for p in (combo, base) if p)

    def voice_hint(self, limit: int = 2, max_chars: int = 600) -> str:
        picked: list[str] = []
        budget = max_chars
        for example in self.examples[:limit]:
            text = example.strip()
            if not text or len(text) > budget:
                continue
            picked.append(text)
            budget -= len(text)
        return "\n".join(picked)


def _clip(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    window = text[:max_chars]
    cut = window.rfind("\n")
    return window[:cut] if cut > 200 else window


class StrategyIndex:
    """役職トークン集合 -> 組み合わせディレクトリ の索引。起動時に 1 回だけ作る。"""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else DEFAULT_ROOT
        self.combos_dir = self.root / COMBOS_DIRNAME
        self.base_dir = self.root / BASE_GUIDES_DIRNAME
        self._index: dict[frozenset[str], Path] = {}
        if self.combos_dir.is_dir():
            for entry in sorted(self.combos_dir.iterdir()):
                if entry.is_dir():
                    self._index[frozenset(entry.name.split("_"))] = entry

    def __len__(self) -> int:
        return len(self._index)

    def guide(self, combo: Iterable[str], role: str) -> Guide:
        """``combo`` はディレクトリ名に使う役職トークン、``role`` は 1 つのトークン。"""
        base_path = self.base_dir / f"{role}.md"
        combo_dir = self._index.get(frozenset(combo))
        combo_path = combo_dir / f"{role}.md" if combo_dir else None
        base, base_examples = split_examples(
            _read(base_path) if base_path.is_file() else ""
        )
        body, examples = split_examples(
            _read(combo_path) if combo_path and combo_path.is_file() else ""
        )
        return Guide(base, body, examples + base_examples)
