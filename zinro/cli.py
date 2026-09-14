"""CLI。イベントを受けて表示するだけで、進行のロジックは持たない。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import (
    DEFAULT_API_KEY_ENV,
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    PROVIDER_OLLAMA,
    PROVIDER_CUSTOM,
    Settings,
)
from .core import events as ev
from .core import store
from .core.engine import Engine, drive
from .llm import LLMError
from .rules import DEFAULT_RULESET, RULESETS

BAR = "=" * 62


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zinro",
        description="LLM 駆動ワンナイト人狼（ローカル Ollama / OpenAI 互換 API）",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="使用するモデル名")
    parser.add_argument("--provider", choices=[PROVIDER_OLLAMA, PROVIDER_CUSTOM], default=PROVIDER_OLLAMA,
                        help="ollama（ローカル）か custom（OpenAI 互換の任意の API。Gemini など）")
    parser.add_argument("--base-url", help=f"接続先。既定は {DEFAULT_OLLAMA_URL}。openai なら /v1 まで含める")
    parser.add_argument("--extra", metavar="JSON", help="リクエストに混ぜる追加パラメータ（JSON）")
    parser.add_argument("--api-key-env", default=DEFAULT_API_KEY_ENV, metavar="NAME")

    game = parser.add_argument_group("ゲーム")
    game.add_argument("--variant", choices=list(RULESETS), default=DEFAULT_RULESET, help="変種")
    game.add_argument("--option", action="append", default=[], metavar="KEY=VALUE",
                      help="変種の設定。例: --option roles=人狼,占い師,狩人,村人 / --option deck=人狼,人狼,占い師,怪盗,いたずら者,村人,村人,吊人")
    game.add_argument("--my-role", metavar="役職", help="自分の役職を指定する（その役職は必ず配られる）")
    game.add_argument("--rounds", type=int, default=2, help="話し合いの周回数（座席順に全員が話す回数）")
    game.add_argument("--seed", type=int, help="乱数シード（再現用）")
    game.add_argument("--auto", action="store_true", help="全員 LLM の自動対局")
    game.add_argument("--debug", action="store_true", help="プロンプトを保存データに残す")
    game.add_argument("--think", action="store_true", help="思考モデルの思考出力を有効にする（遅い）")
    game.add_argument("--log-dir", default="log")

    saved = parser.add_argument_group("保存された対局")
    saved.add_argument("--history", action="store_true", help="保存された対局を一覧表示して終了")
    saved.add_argument("--show", metavar="ID", help="対局の全文を表示して終了")
    saved.add_argument("--resume", metavar="ID", help="未完了の対局を続きから再開")
    return parser


def _parse_extra(raw: str | None) -> dict[str, object]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"エラー: --extra が JSON として読めません: {exc}")
    if not isinstance(parsed, dict):
        raise SystemExit("エラー: --extra は JSON オブジェクトで指定してください")
    return parsed


def parse_options(items: list[str]) -> dict[str, object]:
    """``key=value`` を辞書にする。カンマ区切りはリスト、true/false は真偽値。"""
    options: dict[str, object] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            raise SystemExit(f"エラー: --option は KEY=VALUE の形で指定してください: {item!r}")
        value = value.strip()
        if value.lower() in ("true", "false"):
            options[key.strip()] = value.lower() == "true"
        elif "," in value:
            options[key.strip()] = [v.strip() for v in value.split(",") if v.strip()]
        elif value.isdigit():
            options[key.strip()] = int(value)
        else:
            options[key.strip()] = value
    return options


def settings_from_args(args: argparse.Namespace) -> Settings:
    if args.provider == PROVIDER_CUSTOM and not args.base_url:
        raise SystemExit("エラー: --provider custom には --base-url が必要です")
    options = parse_options(args.option)
    if args.my_role:
        if args.auto:
            raise SystemExit("エラー: --auto では自分の役職を指定できません")
        options["human_role"] = args.my_role
    return Settings(
        model=args.model,
        provider=args.provider,
        base_url=args.base_url or DEFAULT_OLLAMA_URL,
        api_key_env=args.api_key_env,
        extra_body=_parse_extra(args.extra),
        ruleset=args.variant,
        ruleset_options=options,
        talk_rounds=max(1, args.rounds),
        seed=args.seed,
        auto=args.auto,
        debug=args.debug,
        think=args.think,
        log_dir=Path(args.log_dir),
    )


def all_role_names() -> dict[str, str]:
    names: dict[str, str] = {}
    for cls in RULESETS.values():
        names.update({rid: spec.name for rid, spec in cls.roles.items()})
    return names


def show_history(log_dir: Path) -> int:
    summaries = store.list_games(log_dir, all_role_names())
    if not summaries:
        print("保存された対局はありません。")
        return 0
    print(f"{'ID':<22} {'日時':<17} {'変種':<8} {'あなた':<8} {'状態':<10} 結果")
    print("-" * 100)
    for s in summaries:
        stamp = s.started_at.replace("T", " ")[:16] if s.started_at else "?"
        print(f"{s.id:<22} {stamp:<17} {s.ruleset:<8} {(s.human_role or '—'):<8} {s.progress_label:<10} {s.outcome or '—'}")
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
    print(store.describe(payload, all_role_names()))
    return 0


def _ask(prompt: ev.Prompt) -> str:
    if prompt.options and not prompt.free_text:
        while True:
            print(f"  選択肢: {', '.join(prompt.options)}")
            answer = input("  > ").strip()
            if answer in prompt.options:
                return answer
            if answer.isdigit() and 1 <= int(answer) <= len(prompt.options):
                return prompt.options[int(answer) - 1]
            print("  番号か名前で選んでください。")
    return input("  > ")


def render(event: ev.Event) -> None:
    match event:
        case ev.Setup():
            print(BAR)
            print(f"=== {event.title} ===")
            print(BAR)
            print("座席: " + ", ".join(f"{s['name']}{'（あなた）' if s['controller'] == 'human' else ''}" for s in event.seats))
            print(f"カード（{len(event.deck)} 枚、中央 {event.center_count} 枚）: " + "、".join(event.deck))
            print(BAR)
            print(event.rules)
            print(BAR)
        case ev.RoleReveal():
            print(f"\nあなたは【{event.player}】の席です。NPC からは「{event.player}さん」と呼ばれます。")
            print(f"あなたのカードは【{event.role}】です。")
            for line in event.lines:
                print(f"  - {line}")
        case ev.PrivateInfo():
            print("  【あなただけが知ったこと】")
            for line in event.lines:
                print(f"    {line}")
        case ev.Narration():
            print(f"\n🎙️ GM: {event.text}")
        case ev.DiscussionStart():
            print(f"\n{BAR}\n=== 話し合い（{event.rounds} 周）===\n{BAR}")
        case ev.SpeechStart():
            print(f"[{event.speaker} が考えています...]")
        case ev.Speech():
            marker = "  (既出) " if event.replayed else ""
            print(f"{marker}{event.speaker}: {event.text}")
            if event.claim:
                print(f"    ↳ {event.claim}")
        case ev.Prompt():
            print(f"\n{event.message}")
        case ev.Resumed():
            print(f"\n[再開] {event.game_id} を続きから始めます。")
        case ev.Note():
            print(f"  {event.text}")
        case ev.VotesRevealed():
            label = "決選投票" if event.runoff else "投票"
            print(f"\n--- {label} ---")
            for voter, target in event.ballots.items():
                print(f"  {voter} → {target}")
        case ev.RunoffStart():
            print(f"\n決選投票: {', '.join(event.candidates)}")
        case ev.Resolved():
            rows = "  ".join(f"{k}:{v}票" for k, v in event.tally.items())
            print(f"  集計: {rows}")
        case ev.Reveal():
            print("\n--- 種明かし ---")
            for name, card in event.cards.items():
                dealt = event.dealt[name]
                extra = f"（配られたのは {dealt}）" if dealt != card else ""
                print(f"  {name}: {card}{extra}")
            if event.center:
                print(f"  中央: {'、'.join(event.center)}")
        case ev.GameOver():
            print(f"\n{BAR}\n=== {event.headline} ===\n{BAR}")
            print(f"   {event.detail}")
            print(f"   勝者: {'、'.join(event.winners) or 'なし'}")
            usage = event.usage
            print(
                f"\nLLM 呼び出し: {usage['calls']} 回 / 合計 {usage['total_seconds']} 秒 / 平均 {usage['mean_seconds']} 秒"
                f"（再試行 {usage['retries']}, 失敗 {usage['failures']}, 代替 {usage['fallbacks']}）"
            )
            if event.log_path:
                print(f"ログ: {event.log_path}")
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
    try:
        engine = Engine(settings, resume=resume)
        for event in drive(engine, _ask):
            render(event)
    except (LLMError, ValueError) as exc:
        print(f"\n[エラー] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n[中断] ゲームを終了しました。")
        return 130
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
