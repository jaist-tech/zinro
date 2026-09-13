"""CLI フロントエンド。

旧実装は ``sys.argv`` を手で走査していた（``--roles`` の重複も素通し）。
描画はイベントを受けて表示するだけで、ゲーム進行のロジックは持たない。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import events as ev
from . import store
from .config import DEFAULT_HOST, DEFAULT_MODEL, Settings
from .engine import Engine, drive
from .llm import OllamaError
from .roles import Role
from .rules import validate_role_set
from .state import SKIP

BAR = "=" * 62


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zinro",
        description="LLM 駆動ワンナイト人狼（ローカル Ollama）",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="使用する Ollama モデル")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Ollama の URL")
    parser.add_argument(
        "--roles",
        help="4 役職をカンマ区切りで固定（例: 人狼,占い,狩人,村人）",
    )
    parser.add_argument("--rounds", type=int, default=2, help="発言の周回数")
    parser.add_argument("--seed", type=int, help="乱数シード（再現用）")
    parser.add_argument("--auto", action="store_true", help="全員 LLM の自動対局")
    parser.add_argument("--debug", action="store_true", help="プロンプトと決定を表示")
    parser.add_argument(
        "--think", action="store_true", help="思考モデルの思考出力を有効にする（遅い）"
    )
    parser.add_argument(
        "--allow-wolfless",
        action="store_true",
        help="人狼不在の役職組み合わせも許可する（既定は必ず人狼を含める）",
    )
    parser.add_argument(
        "--disclose",
        help="USER に開示する役職をカンマ区切りで指定（例: 人狼,占い）",
    )
    parser.add_argument("--log-dir", default="log", help="ログ出力先")

    saved = parser.add_argument_group("保存された対局")
    saved.add_argument(
        "--history", action="store_true", help="保存された対局を一覧表示して終了"
    )
    saved.add_argument("--show", metavar="ID", help="対局の全文を表示して終了")
    saved.add_argument("--resume", metavar="ID", help="未完了の対局を続きから再開")
    return parser


def settings_from_args(args: argparse.Namespace) -> Settings:
    fixed = None
    if args.roles:
        try:
            fixed = tuple(Role.parse(name) for name in args.roles.split(","))
            validate_role_set(fixed)
        except ValueError as exc:
            raise SystemExit(f"エラー: {exc}")

    disclose = {role: False for role in Role}
    if args.disclose:
        for name in args.disclose.split(","):
            try:
                disclose[Role.parse(name)] = True
            except ValueError as exc:
                raise SystemExit(f"エラー: {exc}")

    return Settings(
        model=args.model,
        host=args.host,
        say_rounds=max(1, args.rounds),
        seed=args.seed,
        auto=args.auto,
        debug=args.debug,
        think=args.think,
        fixed_roles=fixed,
        guarantee_wolf=not args.allow_wolfless,
        disclose=disclose,
        log_dir=Path(args.log_dir),
    )


def show_history(log_dir: Path) -> int:
    summaries = store.list_games(log_dir)
    if not summaries:
        print("保存された対局はありません。")
        return 0
    print(f"{'ID':<22} {'日時':<17} {'場の役職':<18} {'状態':<22} 結果")
    print("-" * 110)
    for s in summaries:
        stamp = s.started_at.replace("T", " ")[:16] if s.started_at else "?"
        roles = "".join(s.roles_in_play)
        print(
            f"{s.id:<22} {stamp:<17} {roles:<18} "
            f"{s.progress_label:<22} {s.outcome_label or '—'}"
        )
    resumable = [s.id for s in summaries if s.resumable]
    if resumable:
        print(f"\n続きから遊べる対局: {', '.join(resumable)}")
        print(f"  例) python run.py --resume {resumable[0]}")
    return 0


def show_game(log_dir: Path, ident: str) -> int:
    try:
        payload = store.load(log_dir, ident)
    except (FileNotFoundError, store.IncompatibleSave) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2
    print(store.describe(payload))
    return 0


def _ask(prompt: ev.Prompt) -> str:
    """``Prompt`` を対話入力で埋める。"""
    if prompt.options and not prompt.free_text:
        allowed = prompt.options
        while True:
            print(f"  選択肢: {', '.join(allowed)}")
            answer = input("  > ").strip()
            if answer in allowed:
                return answer
            upper = answer.upper()
            if upper == SKIP and SKIP in allowed:
                return SKIP
            print("  有効な選択肢を入力してください。")
    return input("  > ")


def render(event: ev.Event) -> None:
    match event:
        case ev.Setup():
            print(BAR)
            print("=== USER 参加型 LLM 駆動ワンナイト人狼 ===")
            print(BAR)
            print(f"プレイヤー: {', '.join(event.players)}")
            print(
                "この対局に出ている役職: "
                + "、".join(role.jp for role in event.roles_in_play)
            )
            print(BAR)
        case ev.RoleReveal():
            print(f"\nあなた（{event.player}）の役職は【{event.role.jp}】です。")
            for line in event.secrets:
                print(f"  - {line}")
        case ev.Disclosure():
            print("\n--- 役職開示（難易度設定）---")
            for line in event.lines:
                print(f"  {line}")
        case ev.NightResolved():
            print(f"\n{event.public_line}")
            if event.private_line:
                print(f"  【あなただけが知る情報】{event.private_line}")
        case ev.RoundStart():
            print(f"\n{BAR}\n=== 発言 Round {event.round} / {event.total} ===\n{BAR}")
        case ev.SpeechStart():
            print(f"[{event.speaker} が考えています...]")
        case ev.Speech():
            marker = "  (既出) " if event.replayed else ""
            print(f"{marker}{event.speaker}: {event.text}")
            if event.decision:
                print(f"    ↳ {event.decision}")
        case ev.Answer():
            print(f"{event.responder}: {event.text}")
        case ev.Prompt():
            print(f"\n{event.message}")
            if event.kind == "question" and event.options:
                print(
                    f"  形式: <相手>: <質問>（相手は {', '.join(event.options)}）"
                    "／終了は done"
                )
        case ev.Resumed():
            print(
                f"\n[再開] {event.game_id} / 発言 {event.said} 件まで復元しました。"
            )
        case ev.Saved():
            pass
        case ev.Note():
            print(f"  {event.text}")
        case ev.VoteCast():
            print(f"  {event.voter} の投票: {event.choice}")
        case ev.VoteTally():
            label = "決選投票の結果" if event.runoff else "投票結果"
            print(f"\n--- {label} ---")
            for key, count in event.result.tally.items():
                name = "処刑なし(SKIP)" if key == SKIP else key
                print(f"  {name}: {count} 票")
        case ev.RunoffStart():
            print(f"\n同票のため {', '.join(event.candidates)} で決選投票を行います。")
        case ev.DictatorFired():
            target = event.redirected_to or "処刑なし"
            print(
                f"\n【独裁者の能力発動】{event.dictator} が投票を無効化 → {target} が処刑対象"
            )
        case ev.NoExecutionNotice():
            print(f"\n処刑なし（{event.reason.value}）")
        case ev.HunterFired():
            print(f"\n【狩人の能力発動】{event.hunter} が {event.target} を処刑")
        case ev.Executed():
            print(f"\n処刑対象: {event.player}")
        case ev.GameOver():
            print(f"\n{BAR}\n=== ゲーム終了 ===\n{BAR}")
            print(f"→ 勝者: {event.outcome.label}")
            print(f"   {event.outcome.detail}")
            print("\n--- 種明かし ---")
            for player, role in event.reveal.items():
                print(f"  {player}: {role.jp}")
            usage = event.usage
            print(
                f"\nLLM 呼び出し: {usage['calls']} 回 / "
                f"合計 {usage['total_seconds']} 秒 / "
                f"平均 {usage['mean_seconds']} 秒"
                f"（再試行 {usage['retries']} 回, 失敗 {usage['failures']} 回）"
            )
            if event.log_path:
                print(f"ログ: {event.log_path}")
                print(
                    "この対局を後から見るには: "
                    f"python run.py --show {Path(event.log_path).parent.name}/"
                    f"{Path(event.log_path).stem}"
                )
            print(BAR)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log_dir = Path(args.log_dir)

    if args.history:
        return show_history(log_dir)
    if args.show:
        return show_game(log_dir, args.show)

    settings = settings_from_args(args)
    resume = None
    if args.resume:
        try:
            resume = store.open_game(log_dir, args.resume)
        except (FileNotFoundError, store.IncompatibleSave) as exc:
            print(f"エラー: {exc}", file=sys.stderr)
            return 2
        print(f"対局 {resume.id} を再開します。\n")

    engine = Engine(settings, resume=resume)
    try:
        for event in drive(engine, _ask):
            render(event)
    except OllamaError as exc:
        print(f"\n[エラー] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n[中断] ゲームを終了しました。")
        return 130
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
