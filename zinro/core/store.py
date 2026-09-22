"""対局の保存・復元・一覧。

``Table`` はそれ自体が直列化できるので、保存はほぼ ``table.to_dict()``。
進行位置は ``table.phase`` と、データから導ける量（夜の手順数、発言数、
投じられた票）で決まる。増分で書くので、途中で落ちても続きから遊べる。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .ruleset import Outcome, Resolution
from .table import PHASE_DONE, Table

STATUS_IN_PROGRESS = "in_progress"
STATUS_FINISHED = "finished"
SCHEMA_VERSION = 3


class IncompatibleSave(ValueError):
    """再開に必要な情報を欠いた保存データ。"""


def snapshot(
    table: Table,
    settings: Any,
    usage: dict[str, Any],
    *,
    resolution: Resolution | None = None,
    outcome: Outcome | None = None,
    started_at: datetime | None = None,
    debug: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA_VERSION,
        "status": STATUS_FINISHED if table.phase == PHASE_DONE else STATUS_IN_PROGRESS,
        "started_at": (started_at or datetime.now()).isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "settings": {
            "model": settings.model,
            "seed": settings.seed,
            "ruleset": settings.ruleset,
            "ruleset_options": dict(settings.ruleset_options),
            "talk_rounds": settings.talk_rounds,
            "language": settings.language,
            "auto": settings.auto,
        },
        "table": table.to_dict(),
        "resolution": resolution.to_dict() if resolution else None,
        "outcome": outcome.to_dict() if outcome else None,
        "usage": usage,
        "debug": debug or [],
    }


def restore(payload: dict[str, Any]) -> Table:
    if payload.get("schema") != SCHEMA_VERSION:
        raise IncompatibleSave(
            f"保存形式が違います（schema={payload.get('schema')!r}、対応は {SCHEMA_VERSION}）。"
        )
    return Table.from_dict(payload["table"])


# ---------------------------------------------------------------- 一覧
@dataclass(slots=True)
class GameSummary:
    id: str
    path: Path
    started_at: str
    ruleset: str
    model: str
    deck: list[str]
    human_role: str | None
    phase: str
    outcome: str | None
    resumable: bool

    @property
    def progress_label(self) -> str:
        if self.outcome:
            return "終了"
        return {
            "setup": "配役", "night": "夜", "day": "話し合い",
            "vote": "投票", "runoff": "決選投票", "aftermath": "処刑の解決",
        }.get(self.phase, self.phase)


def game_id(path: Path) -> str:
    return f"{path.parent.name}/{path.stem}"


def read(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _summary(path: Path, payload: dict[str, Any], deck_names: dict[str, str]) -> GameSummary:
    table = payload.get("table") or {}
    seats = table.get("seats") or []
    human = next((s["name"] for s in seats if s.get("controller") == "human"), None)
    dealt = table.get("dealt") or {}
    cards = [*dealt.values(), *(table.get("center_dealt") or [])]
    outcome = payload.get("outcome") or {}
    return GameSummary(
        id=game_id(path),
        path=path,
        started_at=payload.get("started_at", ""),
        ruleset=(payload.get("settings") or {}).get("ruleset", table.get("ruleset", "?")),
        model=(payload.get("settings") or {}).get("model", "?"),
        deck=[deck_names.get(c, c) for c in cards],
        human_role=deck_names.get(dealt.get(human, ""), dealt.get(human)) if human else None,
        phase=table.get("phase", "?"),
        outcome=outcome.get("headline"),
        resumable=payload.get("status") != STATUS_FINISHED,
    )


def list_games(log_dir: Path | str, deck_names: dict[str, str] | None = None, kind: str = "game") -> list[GameSummary]:
    root = Path(log_dir) / kind
    if not root.is_dir():
        return []
    summaries = []
    for path in sorted(root.glob("*/*.json"), reverse=True):
        payload = read(path)
        if payload and payload.get("schema") == SCHEMA_VERSION:
            summaries.append(_summary(path, payload, deck_names or {}))
    return summaries


def resolve(log_dir: Path | str, ident: str, kind: str = "game") -> Path | None:
    root = Path(log_dir) / kind
    candidate = root / f"{ident}.json"
    if candidate.is_file():
        return candidate
    matches = [p for p in root.glob("*/*.json") if p.stem == ident or game_id(p) == ident]
    return matches[0] if matches else None


def load(log_dir: Path | str, ident: str, kind: str = "game") -> dict[str, Any]:
    path = resolve(log_dir, ident, kind)
    if path is None:
        raise FileNotFoundError(f"対局 {ident!r} が見つかりません")
    payload = read(path)
    if payload is None:
        raise IncompatibleSave(f"{path} を読めません")
    return payload


@dataclass(slots=True)
class SavedGame:
    id: str
    path: Path
    payload: dict[str, Any]


def open_game(log_dir: Path | str, ident: str, kind: str = "game") -> SavedGame:
    path = resolve(log_dir, ident, kind)
    if path is None:
        raise FileNotFoundError(f"対局 {ident!r} が見つかりません")
    payload = read(path)
    if payload is None or payload.get("schema") != SCHEMA_VERSION:
        raise IncompatibleSave(f"{path} は再開できる形式ではありません")
    if payload.get("status") == STATUS_FINISHED:
        raise IncompatibleSave(f"対局 {ident} は既に終了しています")
    return SavedGame(id=game_id(path), path=path, payload=payload)


def describe(payload: dict[str, Any], deck_names: dict[str, str] | None = None) -> str:
    """保存データを人が読める形にする。"""
    names = deck_names or {}
    table = payload.get("table") or {}
    lines = [
        f"# {payload.get('started_at', '?')} / {(payload.get('settings') or {}).get('ruleset', '?')} / {(payload.get('settings') or {}).get('model', '?')}",
        "## 配役",
    ]
    for seat in table.get("seats") or []:
        n = seat["name"]
        dealt = table.get("dealt", {}).get(n, "?")
        now = table.get("cards", {}).get(n, dealt)
        mark = "（あなた）" if seat.get("controller") == "human" else ""
        moved = f" → {names.get(now, now)}" if now != dealt else ""
        lines.append(f"- {n}{mark}: {names.get(dealt, dealt)}{moved}")
    center = table.get("center") or []
    if center:
        lines.append(f"- 中央: {'、'.join(names.get(c, c) for c in center)}")
    lines.append("## 進行")
    lines.extend(f"- GM: {a}" for a in table.get("announcements") or [])
    lines.append("## 会話")
    lines.extend(f"- {u['speaker']}: {u['text']}" for u in table.get("transcript") or [])
    if table.get("ballots"):
        lines.append("## 投票")
        lines.extend(f"- {v} → {t}" for v, t in table["ballots"].items())
    res = payload.get("resolution")
    if res:
        lines.extend(f"- {l}" for l in res.get("lines", []))
    outcome = payload.get("outcome")
    if outcome:
        lines.append(f"## 結果: {outcome['headline']}\n{outcome['detail']}")
    return "\n".join(lines)
