"""``combos_4`` 戦略コーパスの読み込み。

コーパスは 2 層になっている。

* ``_base_guides/<役職>.md`` — その役職の、**組み合わせに依存しない**立ち回り
* ``combos_4/<組合せ>/<役職>.md`` — **この組み合わせ固有**の戦術

読み込みはこの 2 つを連結するだけで、本文には手を加えない。

以前はすべてを組み合わせ側の 141 ファイルに書き、共通部分（一人称の規約、
HTML タグ禁止、文字数、``<ctx:secret>`` への言及）を読み込み時に正規表現で
削っていた。重複はデータ側にあるのに読み出し側で誤魔化す形で、しかも
その正規表現が本文を誤って削る危険が常にあった。いまは重複そのものを
コーパスから外してある。書式や一貫性の規約はコードが強制する
（``guard`` と ``decision``）ので、どの ``.md`` にも書かない。

旧実装はディレクトリ名を ``"_".join(sorted(役職名))`` で組んでいたが、
日本語のコードポイント順はディスク上の並びと一致しないため、毎回
``os.listdir`` の全走査 fallback に救われていた。いまは起動時に索引を作る。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .roles import Role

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
    """本文と、``` で囲まれた発言例を分ける。

    発言例は台詞フェーズの口調参考として使う。旧実装は
    ``RAG_STRIP_EXAMPLES`` で捨てていたが、決定が済んでいて言い換える
    だけの工程では、これが最も有用な材料になる。
    """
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

    def __bool__(self) -> bool:
        return bool(self.base or self.combo or self.examples)

    @property
    def tactics(self) -> str:
        parts = []
        if self.combo:
            parts.append(self.combo)
        if self.base:
            parts.append(self.base)
        return "\n\n".join(parts)

    def tactics_brief(self, max_chars: int = 1800) -> str:
        """決定フェーズ用。予算を超える場合は**共通の層から**削る。

        組み合わせ固有の記述のほうが局面に直結するので、こちらを優先して残す。
        """
        combo = self.combo
        if len(combo) >= max_chars:
            return _clip(combo, max_chars)
        if not self.base:
            return combo
        room = max_chars - len(combo) - 2
        base = _clip(self.base, room) if room > 200 else ""
        return "\n\n".join(p for p in (combo, base) if p)

    def voice_hint(self, limit: int = 2, max_chars: int = 600) -> str:
        """台詞フェーズ用。口調の参考として発言例を渡す。"""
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
    """役職集合 -> 組み合わせディレクトリ の索引。起動時に 1 回だけ作る。"""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else DEFAULT_ROOT
        self.combos_dir = self.root / COMBOS_DIRNAME
        self.base_dir = self.root / BASE_GUIDES_DIRNAME
        self._index: dict[frozenset[str], Path] = {}
        self._build()

    def _build(self) -> None:
        if not self.combos_dir.is_dir():
            return
        for entry in sorted(self.combos_dir.iterdir()):
            if entry.is_dir():
                self._index[frozenset(entry.name.split("_"))] = entry

    def __len__(self) -> int:
        return len(self._index)

    @property
    def combos(self) -> list[str]:
        return sorted(path.name for path in self._index.values())

    def combo_dir(self, roles: tuple[Role, ...]) -> Path | None:
        return self._index.get(frozenset(role.jp for role in roles))

    def base_path(self, role: Role) -> Path | None:
        path = self.base_dir / f"{role.jp}.md"
        return path if path.is_file() else None

    def combo_path(self, roles: tuple[Role, ...], role: Role) -> Path | None:
        combo = self.combo_dir(roles)
        if combo is None:
            return None
        path = combo / f"{role.jp}.md"
        return path if path.is_file() else None

    def guide(self, roles: tuple[Role, ...], role: Role) -> Guide:
        """役職共通の層と組み合わせ固有の層を読んで束ねる。"""
        base_path = self.base_path(role)
        combo_path = self.combo_path(roles, role)
        base, base_examples = split_examples(
            _read(base_path) if base_path else ""
        )
        combo, combo_examples = split_examples(
            _read(combo_path) if combo_path else ""
        )
        # 組み合わせ固有の発言例を先に使う。
        return Guide(base, combo, combo_examples + base_examples)
