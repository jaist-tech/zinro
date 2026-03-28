#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_scenario_notes.py

combos_4 以下の各ディレクトリにある README.md からシナリオ情報を抽出し、
各役職ファイル (人狼.md など) に「シナリオ固有メモ」セクションを追加するスクリプト。

既に同セクションが存在する場合は上書きする。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
COMBOS_ROOT = ROOT / "combos_4"


def parse_player_roles(readme_text: str) -> Dict[str, str]:
    """
    README.md の Meta Information から P番号 → 役職 のマッピングを取得する。
    形式例:
    - player_roles:
        - 1: "占い"
    """
    pattern = re.compile(r"-\s+(\d+):\s*\"([^\"]+)\"")
    roles = dict(pattern.findall(readme_text))
    return roles


def extract_game_flow(readme_text: str) -> List[str]:
    """Game Flow Summary セクションの箇条書き本文を返す。"""
    flow_pattern = re.compile(r"# Game Flow Summary\n(?P<body>(?:- .*(?:\n|$))+)", re.MULTILINE)
    m = flow_pattern.search(readme_text)
    if not m:
        return []
    body = m.group("body")
    bullets = [line.strip() for line in body.splitlines() if line.strip().startswith("- ")]
    return bullets


def normalise_bullet(text: str, mapping: Dict[str, str]) -> Tuple[str, List[str]]:
    """
    箇条書き1件を受け取り、`占い役が…` のような文章に変換すると同時に、関係する役職のリストを返す。
    """
    raw = text.lstrip("- ").strip()
    involved_roles: List[str] = []

    def repl(match: re.Match) -> str:
        pid = match.group(1)
        role = match.group(2)
        resolved = mapping.get(pid, role)
        if resolved not in involved_roles:
            involved_roles.append(resolved)
        return f"{resolved}役"

    # P1(占い) の形を first pass で処理
    cleaned = re.sub(r"P(\d+)\(([^)]+)\)", repl, raw)

    # 残った P1 をロール名に置換
    def repl_pid(match: re.Match) -> str:
        pid = match.group(1)
        resolved = mapping.get(pid)
        if resolved:
            if resolved not in involved_roles:
                involved_roles.append(resolved)
            return f"{resolved}役"
        return f"プレイヤー{pid}"

    cleaned = re.sub(r"P(\d+)", repl_pid, cleaned)

    # 括弧付き役職名を統一: 例) 占い を占い役
    cleaned = re.sub(r"([人狼占い狂人吊人独裁狩人村人])", lambda m: f"{m.group(1)}", cleaned)

    return cleaned, involved_roles


def merge_notes(existing: str, notes: List[str]) -> str:
    """既存のファイルに「## シナリオ固有メモ」を挿入/更新した新テキストを返す。"""
    section_header = "## シナリオ固有メモ"
    section_body = "\n".join(f"- {note}" for note in notes) or "- （特記事項なし）"
    new_section = f"{section_header}\n{section_body}\n"

    pattern = re.compile(rf"{re.escape(section_header)}\n(?:- .*(?:\n|$))*", re.MULTILINE)
    if pattern.search(existing):
        return pattern.sub(new_section, existing)
    else:
        if existing.rstrip().endswith("\n"):
            return existing.rstrip() + "\n\n" + new_section
        else:
            return existing.rstrip() + "\n\n" + new_section


def process_combo(combo_dir: Path) -> None:
    readme = combo_dir / "README.md"
    if not readme.exists():
        return
    readme_text = readme.read_text(encoding="utf-8")
    mapping = parse_player_roles(readme_text)
    bullets = extract_game_flow(readme_text)
    if not bullets:
        return

    role_notes: Dict[str, List[str]] = {}
    for bullet in bullets:
        cleaned, roles = normalise_bullet(bullet, mapping)
        for role in roles:
            role_notes.setdefault(role, []).append(cleaned)

    for role_jp, notes in role_notes.items():
        md_path = combo_dir / f"{role_jp}.md"
        if not md_path.exists():
            continue
        existing = md_path.read_text(encoding="utf-8")
        updated = merge_notes(existing, notes)
        md_path.write_text(updated, encoding="utf-8")


def main() -> None:
    for combo_dir in sorted(COMBOS_ROOT.iterdir()):
        if not combo_dir.is_dir():
            continue
        process_combo(combo_dir)


if __name__ == "__main__":
    main()
