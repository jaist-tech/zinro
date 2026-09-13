"""対局の保存・復元・一覧。

``Engine.run()`` はジェネレータで、進行位置はその局所変数にしか無い。
ジェネレータは直列化できないので、再起動をまたいで続きを遊ぶには
進行位置を**データとして**持つ必要がある。

ただし位置のほとんどは既に保存している内容から導出できるため
（``state.Progress`` の説明を参照）、ここで面倒を見るのは

* 途中経過を**増分で**書き出すこと（旧実装は終局時に 1 回だけ書いていた）
* 読み戻して ``GameState`` / ``Progress`` を組み立て直すこと
* 過去の対局を一覧・閲覧できるようにすること

の 3 つ。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .roles import Role
from .rules import Outcome
from .state import (
    SKIP,
    Claim,
    Commitment,
    Divination,
    GameState,
    PlayerId,
    Progress,
    Utterance,
)

STATUS_IN_PROGRESS = "in_progress"
STATUS_FINISHED = "finished"

#: 保存形式の版。これと一致しない記録は読まない。
SCHEMA_VERSION = 2


class IncompatibleSave(ValueError):
    """再開に必要な情報を欠いた保存データ。"""


# ---------------------------------------------------------------- 書き出し
def snapshot(
    state: GameState,
    progress: Progress,
    settings: Any,
    usage: dict[str, Any],
    *,
    outcome: Outcome | None = None,
    executed: PlayerId | None = None,
    started_at: datetime | None = None,
    debug: list[str] | None = None,
) -> dict[str, Any]:
    """いまの対局を JSON 化できる辞書にする。"""
    return {
        "schema": SCHEMA_VERSION,
        "status": STATUS_FINISHED if progress.finished else STATUS_IN_PROGRESS,
        "started_at": (started_at or datetime.now()).isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "settings": {
            "model": settings.model,
            "seed": settings.seed,
            "say_rounds": settings.say_rounds,
            "auto": settings.auto,
        },
        "players": list(state.players),
        "human": state.human,
        "roles_in_play": [role.jp for role in state.selected_roles],
        "assignment": {p: state.roles[p].jp for p in state.players},
        "divination": (
            {
                "seer": state.divination.seer,
                "target": state.divination.target,
                "seen": state.divination.seen,
            }
            if state.divination
            else None
        ),
        "transcript": [
            {"round": u.round, "speaker": u.speaker, "text": u.text}
            for u in state.transcript
        ],
        "questions": [
            {"target": t, "question": q, "answer": a} for t, q, a in state.questions
        ],
        "commitments": {
            p: {
                "co": c.co,
                "co_history": list(c.co_history),
                "declared_vote": c.declared_vote,
                "claim": (
                    {"target": c.claim.target, "result": c.claim.result}
                    if c.claim
                    else None
                ),
            }
            for p, c in state.commitments.items()
        },
        "progress": {
            "phase": progress.phase,
            "questions_done": progress.questions_done,
        },
        "ballots": dict(progress.ballots),
        "runoff_ballots": dict(progress.runoff_ballots) or None,
        "executed": executed,
        "outcome": (
            {
                "camp": outcome.camp.value,
                "solo": outcome.solo.jp if outcome.solo else None,
                "detail": outcome.detail,
                "label": outcome.label,
            }
            if outcome
            else None
        ),
        "usage": usage,
        "debug": debug or [],
    }


# ---------------------------------------------------------------- 読み戻し
def _parse_claim(raw: Any) -> Claim | None:
    if not raw:
        return None
    return Claim(target=raw["target"], result=raw["result"])


def restore(payload: dict[str, Any]) -> tuple[GameState, Progress]:
    """保存データから ``GameState`` と ``Progress`` を組み立て直す。"""
    if payload.get("schema") != SCHEMA_VERSION:
        raise IncompatibleSave(
            f"保存形式が違います（schema={payload.get('schema')!r}、"
            f"対応しているのは {SCHEMA_VERSION}）。"
        )

    players = tuple(payload["players"])
    roles = {p: Role.parse(name) for p, name in payload["assignment"].items()}
    selected = tuple(Role.parse(name) for name in payload["roles_in_play"])

    state = GameState(
        players=players,
        roles=roles,
        human=payload.get("human"),
        selected_roles=selected,
    )

    div = payload.get("divination")
    if div:
        state.divination = Divination(
            seer=div["seer"], target=div["target"], seen=div["seen"]
        )

    for item in payload.get("transcript", []):
        state.record(
            Utterance(
                round=item["round"], speaker=item["speaker"], text=item["text"]
            )
        )

    for item in payload.get("questions", []):
        state.questions.append((item["target"], item["question"], item["answer"]))

    for player, raw in (payload.get("commitments") or {}).items():
        if player not in state.commitments:
            continue
        commitment = Commitment(
            co=raw.get("co"),
            claim=_parse_claim(raw.get("claim")),
            co_history=list(raw.get("co_history") or []),
            declared_vote=raw.get("declared_vote"),
        )
        state.commitments[player] = commitment

    saved = payload["progress"]
    progress = Progress(
        phase=saved["phase"],
        questions_done=bool(saved["questions_done"]),
        ballots=dict(payload["ballots"] or {}),
        runoff_ballots=dict(payload["runoff_ballots"] or {}),
    )
    return state, progress


# ---------------------------------------------------------------- 一覧
@dataclass(slots=True)
class GameSummary:
    id: str
    path: Path
    started_at: str
    updated_at: str
    model: str
    roles_in_play: list[str]
    human_role: str | None
    status: str
    outcome_label: str | None
    said: int
    total_turns: int
    resumable: bool

    @property
    def finished(self) -> bool:
        return self.status == STATUS_FINISHED

    @property
    def progress_label(self) -> str:
        if self.finished:
            return "完了"
        return f"進行中（発言 {self.said}/{self.total_turns}）"


def game_id(path: Path) -> str:
    """``20260913/game_132142`` の形の識別子。"""
    return f"{path.parent.name}/{path.stem}"


def _summary(path: Path, payload: dict[str, Any]) -> GameSummary:
    outcome = payload.get("outcome") or {}
    settings = payload["settings"]
    status = payload["status"]
    assignment = payload["assignment"]
    human = payload["human"]

    return GameSummary(
        id=game_id(path),
        path=path,
        started_at=payload["started_at"],
        updated_at=payload["updated_at"],
        model=settings["model"],
        roles_in_play=list(payload["roles_in_play"]),
        human_role=assignment.get(human) if human else None,
        status=status,
        outcome_label=outcome.get("label"),
        said=len(payload["transcript"]),
        total_turns=settings["say_rounds"] * len(payload["players"]),
        resumable=status != STATUS_FINISHED,
    )


@dataclass(slots=True)
class SavedGame:
    """読み込んだ保存データと、その所在。"""

    id: str
    path: Path
    payload: dict[str, Any]


def read(path: Path) -> dict[str, Any] | None:
    """読める場合だけ辞書を返す。

    書き込み途中で落ちた記録や、対応しない版の記録は ``None``。
    一覧が例外で落ちるほうが困るので、黙って飛ばす。
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA_VERSION:
        return None
    return payload


def list_games(log_dir: Path | str, kind: str = "game") -> list[GameSummary]:
    """保存済みの対局を新しい順に返す。"""
    root = Path(log_dir) / kind
    if not root.is_dir():
        return []
    summaries = []
    for path in root.glob("*/*.json"):
        payload = read(path)
        if payload is not None:
            summaries.append(_summary(path, payload))
    summaries.sort(key=lambda s: (s.updated_at, s.id), reverse=True)
    return summaries


def resolve(log_dir: Path | str, ident: str, kind: str = "game") -> Path | None:
    """``20260913/game_132142`` や ``game_132142`` からファイルを引く。"""
    root = Path(log_dir) / kind
    direct = root / f"{ident}.json"
    if direct.is_file():
        return direct
    matches = sorted(root.glob(f"*/{ident}.json"))
    if matches:
        return matches[-1]
    matches = sorted(root.glob(f"*/{Path(ident).name}.json"))
    return matches[-1] if matches else None


def load(log_dir: Path | str, ident: str, kind: str = "game") -> dict[str, Any]:
    path = resolve(log_dir, ident, kind)
    if path is None:
        raise FileNotFoundError(f"対局 {ident!r} が見つかりません")
    payload = read(path)
    if payload is None:
        raise IncompatibleSave(f"対局 {ident!r} の記録を読めません")
    return payload


def open_game(log_dir: Path | str, ident: str, kind: str = "game") -> SavedGame:
    """再開のために保存データを開く。"""
    path = resolve(log_dir, ident, kind)
    if path is None:
        raise FileNotFoundError(f"対局 {ident!r} が見つかりません")
    payload = read(path)
    if payload is None:
        raise IncompatibleSave(f"対局 {ident!r} の記録を読めません")
    if payload["status"] == STATUS_FINISHED:
        raise IncompatibleSave(f"対局 {ident!r} は既に決着しています")
    return SavedGame(id=game_id(path), path=path, payload=payload)


# ---------------------------------------------------------------- 閲覧
def describe(payload: dict[str, Any]) -> str:
    """1 対局の全文を Markdown にする。履歴表示と ``--show`` で共用。"""
    lines: list[str] = []
    settings = payload["settings"]
    roles = "、".join(payload["roles_in_play"])
    human = payload["human"]

    lines.append(f"### {payload['started_at']}")
    lines.append("")
    lines.append(f"- モデル: `{settings['model']}`")
    lines.append(f"- 場の役職: {roles} + 村長")
    if human:
        lines.append(f"- あなた（{human}）: **{payload['assignment'][human]}**")
    if settings.get("seed") is not None:
        lines.append(f"- seed: `{settings['seed']}`")

    div = payload.get("divination")
    if div:
        lines.append(f"- 夜の占い: {div['seer']} → {div['target']} は **{div['seen']}**")
    lines.append("")

    transcript = payload.get("transcript") or []
    if transcript:
        lines.append("#### 発言")
        current = None
        for item in transcript:
            if item["round"] != current:
                current = item["round"]
                lines.append("")
                lines.append(f"**Round {current}**")
            lines.append(f"- **{item['speaker']}**: {item['text']}")
        lines.append("")

    questions = payload.get("questions") or []
    if questions:
        lines.append("#### 質問フェーズ")
        for item in questions:
            lines.append(f"- Q → **{item['target']}**: {item['question']}")
            lines.append(f"  - {item['answer']}")
        lines.append("")

    commitments = payload.get("commitments") or {}
    public = {
        p: c for p, c in commitments.items() if c.get("co") or c.get("claim")
    }
    if public:
        lines.append("#### CO と占い報告")
        for player, c in public.items():
            parts = [f"CO={c.get('co') or '黙秘'}"]
            claim = _parse_claim(c.get("claim"))
            if claim:
                parts.append(f"報告={claim.describe()}")
            if c.get("co_history"):
                parts.append(f"※以前は「{'→'.join(c['co_history'])}」")
            lines.append(f"- **{player}**: {' / '.join(parts)}")
        lines.append("")

    ballots = payload.get("ballots") or {}
    if ballots:
        lines.append("#### 投票")
        cast = "  ".join(
            f"{voter}→{'処刑なし' if choice == SKIP else choice}"
            for voter, choice in ballots.items()
        )
        lines.append(f"- {cast}")
        runoff = payload.get("runoff_ballots")
        if runoff:
            again = "  ".join(f"{v}→{c}" for v, c in runoff.items())
            lines.append(f"- 決選投票: {again}")
        lines.append("")

    executed = payload.get("executed")
    outcome = payload.get("outcome") or {}
    assignment = payload.get("assignment") or {}
    if executed:
        lines.append(f"**処刑**: {executed}（{assignment.get(executed, '?')}）")
    elif payload.get("status") == STATUS_FINISHED:
        lines.append("**処刑なし**")
    if outcome:
        lines.append("")
        lines.append(f"**勝者: {outcome.get('label') or outcome.get('camp')}**")
        if outcome.get("detail"):
            lines.append(f"　{outcome['detail']}")
    if payload.get("status") == STATUS_IN_PROGRESS:
        lines.append("")
        lines.append("_この対局はまだ進行中です。_")

    if assignment:
        lines.append("")
        lines.append("#### 種明かし")
        lines.append(
            "　".join(f"{p}={r}" for p, r in assignment.items())
            if payload.get("status") == STATUS_FINISHED
            else "_（進行中のため伏せています）_"
        )

    usage = payload.get("usage") or {}
    if usage:
        lines.append("")
        lines.append(
            f"_LLM 呼び出し {usage.get('calls', 0)} 回 / "
            f"合計 {usage.get('total_seconds', 0)} 秒 / "
            f"平均 {usage.get('mean_seconds', 0)} 秒_"
        )
    return "\n".join(lines)
