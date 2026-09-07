"""``combos_4`` 戦略コーパスの読み込み。

旧実装の問題:

* ディレクトリ名を ``"_".join(sorted(役職名))`` で組んでいたが、日本語の
  コードポイント順は ``人狼_占い_村人_狩人`` になり、ディスク上の
  ``人狼_占い_狩人_村人`` と一致しない。毎回 ``os.listdir`` の全走査
  fallback に救われていた。
* 村長（USER 相当）の戦略ファイルは 35 組み合わせ中 1 つにしか存在せず、
  ``--auto`` では村長 NPC の戦略が丸ごと空だった（実測 0 文字）。
* コーパス側に、エンジンが出力しない ``<ctx:secret>`` への言及（24 ファイル）、
  エンジンが回さない Round 3/4 への言及（23 ファイル）、コードが 250 文字で
  切っているのに「150文字未満禁止」と書いた記述（149 ファイル）が残っていた。

二段構成に移行したので、コーパスの役割は「唯一の真相」から
「話術と状況判断のヒント」に変わる。決定に効く部分（``tactics``）と
語り口に効く部分（``voice``）を分けて渡す。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .roles import Role

COMBOS_DIRNAME = "combos_4"
BASE_GUIDES_DIRNAME = "_base_guides"

#: リポジトリのルート。カレントディレクトリに依存せずコーパスを見つけるための既定値。
#: 旧実装は ``os.path.join("combos_4", ...)`` と相対パス固定だったため、
#: 別のディレクトリから起動すると戦略が黙って空になっていた。
DEFAULT_ROOT = Path(__file__).resolve().parents[1]

#: 見出しごと落とす節。コードで担保するようになった規約や、
#: エンジンが出力しないタグへの言及。
_DROP_SECTIONS = re.compile(r"一人称|自己客観視|秘密情報を確認|ctx:secret")

#: 行単位で落とす記述。書式・文字数の規約はコード側で強制する。
_DROP_LINES = (
    re.compile(r"ctx:secret"),
    re.compile(r"HTML\s*タグ"),
    re.compile(r"\d+\s*文字(未満|以上|程度)"),
    re.compile(r"一人称|客観視|「[A-D]さん」など自分の名前"),
    re.compile(r"箇条書き"),
    re.compile(r"Round\s*[3-9]"),
    re.compile(r"^\s*#{1,6}\s*$"),
)

_CODE_BLOCK = re.compile(r"```(.*?)```", re.S)
_HEADING = re.compile(r"^(#{1,6})\s*(.+?)\s*$")


class StrategyIndex:
    """役職集合 -> 組み合わせディレクトリ の索引。

    起動時に 1 回だけ構築する。旧実装のような呼び出しごとの全走査をしない。
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else DEFAULT_ROOT
        self.combos_dir = self.root / COMBOS_DIRNAME
        self._index: dict[frozenset[str], Path] = {}
        self._base_dirs: list[Path] = []
        self._build()

    def _build(self) -> None:
        if not self.combos_dir.is_dir():
            return
        for entry in sorted(self.combos_dir.iterdir()):
            if not entry.is_dir():
                continue
            if entry.name == BASE_GUIDES_DIRNAME:
                self._base_dirs.append(entry)
                continue
            self._index[frozenset(entry.name.split("_"))] = entry
        root_base = self.root / BASE_GUIDES_DIRNAME
        if root_base.is_dir():
            self._base_dirs.append(root_base)

    def __len__(self) -> int:
        return len(self._index)

    @property
    def combos(self) -> list[str]:
        return sorted(path.name for path in self._index.values())

    def combo_dir(self, roles: tuple[Role, ...]) -> Path | None:
        return self._index.get(frozenset(role.jp for role in roles))

    def guide_path(self, roles: tuple[Role, ...], role: Role) -> Path | None:
        """役職ガイドの実体を返す。組み合わせ固有 → 共通ガイド の順に探す。"""
        combo = self.combo_dir(roles)
        if combo is not None:
            candidate = combo / f"{role.jp}.md"
            if candidate.is_file():
                return candidate
        for base in self._base_dirs:
            for name in (f"{role.jp}.md", f"{role.jp}_improved.md"):
                candidate = base / name
                if candidate.is_file():
                    return candidate
        return None

    def raw_guide(self, roles: tuple[Role, ...], role: Role) -> str:
        path = self.guide_path(roles, role)
        if path is None:
            return ""
        return _read(path)

    def guide(self, roles: tuple[Role, ...], role: Role) -> Guide:
        return parse_guide(self.raw_guide(roles, role))


@lru_cache(maxsize=256)
def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:  # pragma: no cover - 環境依存
        return ""


class Guide:
    """1 役職ガイドを「戦術」と「語り口」に分けて保持する。"""

    __slots__ = ("tactics", "examples")

    def __init__(self, tactics: str, examples: list[str]) -> None:
        self.tactics = tactics
        self.examples = examples

    def __bool__(self) -> bool:
        return bool(self.tactics or self.examples)

    def tactics_brief(self, max_chars: int = 1800) -> str:
        """決定フェーズ用。全文を毎回入れるとプロンプトが膨らむので頭を切る。"""
        if len(self.tactics) <= max_chars:
            return self.tactics
        window = self.tactics[:max_chars]
        cut = window.rfind("\n")
        return window[:cut] if cut > 200 else window

    def voice_hint(self, limit: int = 2, max_chars: int = 600) -> str:
        """台詞フェーズ用。口調の参考として発言例を渡す。

        旧実装は ``RAG_STRIP_EXAMPLES`` で発言例を落としていたが、
        「決定は済んでいて言い換えるだけ」の工程では発言例が最も有用な材料になる。
        """
        picked: list[str] = []
        budget = max_chars
        for example in self.examples[:limit]:
            text = example.strip()
            if not text or len(text) > budget:
                continue
            picked.append(text)
            budget -= len(text)
        return "\n".join(picked)


def parse_guide(raw: str) -> Guide:
    """Markdown ガイドから陳腐化した規約を落とし、発言例を切り出す。"""
    if not raw:
        return Guide("", [])

    examples = [m.group(1).strip() for m in _CODE_BLOCK.finditer(raw)]
    body = _CODE_BLOCK.sub("", raw)

    kept: list[str] = []
    skip_depth: int | None = None
    for line in body.splitlines():
        heading = _HEADING.match(line)
        if heading:
            depth = len(heading.group(1))
            title = heading.group(2)
            if skip_depth is not None and depth <= skip_depth:
                skip_depth = None
            if skip_depth is None and _DROP_SECTIONS.search(title):
                skip_depth = depth
                continue
        if skip_depth is not None:
            continue
        if any(pattern.search(line) for pattern in _DROP_LINES):
            continue
        kept.append(line)

    text = "\n".join(kept)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return Guide(text, examples)
