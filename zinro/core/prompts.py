"""NPC 向けプロンプトの組み立て。役職名で分岐せず、``Ruleset`` から文言を受け取る。

system には「自分が誰で、何を知っていて、ルールが何か」という不変の前提を、
user には「いま何が起きていて、何を答えるか」だけを置く。
"""

from __future__ import annotations

import random

from .ruleset import Ruleset, Step
from .table import NONE, SILENT, PlayerName, Table


def _shuffled(rng: random.Random, items: list[str]) -> list[str]:
    """選択肢の並びで答えが偏らないよう、毎回並べ替える。"""
    items = list(items)
    rng.shuffle(items)
    return items


def claims_table(table: Table, rules: Ruleset, viewer: PlayerName) -> str:
    rows: list[str] = []
    for name in table.names:
        history = table.claim_history(name)
        if not history:
            continue
        label = f"{name}（私）" if name == viewer else name
        line = f"- {label}: {rules.describe_claim(history[-1])}"
        earlier = [c for c in history[:-1] if c.role != history[-1].role]
        if earlier:
            line += f"（以前は「{'」→「'.join(c.role for c in earlier)}」と名乗っていた）"
        rows.append(line)
    return "\n".join(rows) if rows else "（まだ誰も役職を明かしていない）"


def transcript_text(table: Table, viewer: PlayerName, budget: int = 3000) -> str:
    """会話ログを、古い方から落として予算に収める。"""
    lines = [
        f"{u.speaker}{'（私）' if u.speaker == viewer else ''}: {u.text}"
        for u in table.transcript
    ]
    if not lines:
        return "（まだ誰も話していない）"
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        total += len(line) + 1
        if total > budget and kept:
            break
        kept.append(line)
    return "\n".join(reversed(kept))


def announcements_text(table: Table) -> str:
    return "\n".join(f"GM: {a}" for a in table.announcements) or "（なし）"


# ---------------------------------------------------------------- system
def system_prompt(table: Table, rules: Ruleset, name: PlayerName) -> str:
    facts = "\n".join(f"- {f.text}" for f in table.facts[name]) or "- （夜に得た情報はない）"
    blocks = [
        f"あなたは「{name}」。{rules.title}を {len(table.seats)} 人で遊んでいるプレイヤーの 1 人です。"
        f"参加者は {', '.join(table.names)}。",
        rules.rules_text(table),
        "【あなたのカード（配られたとき）】\n"
        f"{rules.role_name(table.dealt[name])}: {rules.roles[table.dealt[name]].brief}",
        f"【あなたが夜に知ったこと】\n{facts}",
    ]
    known = rules.known_role(table, name)
    if known != table.dealt[name]:
        spec = rules.roles[known]
        blocks.append(
            f"【いまのあなた】\n夜の交換で、あなたのカードはいま「{spec.name}」（{spec.team}）です。"
            f"勝敗はこちらで決まります。{spec.brief}"
        )
    hint = rules.strategy_hint(table, name)
    if hint:
        blocks.append(f"【立ち回りの参考】\n{hint}")
    blocks.append(
        "【厳守】\n"
        f"- あなたは「{name}」。自分を指すときは「私」と言う。\n"
        "- 秘密を明かすかどうかは戦略次第だが、明かすと決めたこと以外は口に出さない。\n"
        "- 日本語だけで、話し言葉で話す。箇条書き・見出し・記号・英語は使わない。\n"
        "- この指示文の見出しや条件文をそのまま出力しない。"
    )
    return "\n\n".join(blocks)


# ---------------------------------------------------------------- user
def speak_prompt(
    table: Table,
    rules: Ruleset,
    name: PlayerName,
    *,
    min_chars: int,
    max_chars: int,
    retry_note: str | None = None,
) -> str:
    last = table.last_utterance()
    addressed = last is not None and name in last.addressed
    stance = table.current_claim(name)
    blocks = [
        f"【GM の進行】\n{announcements_text(table)}",
        f"【公開されている主張】\n{claims_table(table, rules, name)}",
        f"【これまでの会話】\n{transcript_text(table, name)}",
    ]
    if stance is not None:
        blocks.append(f"あなたはこれまで公の場で「{rules.describe_claim(stance)}」という立場をとっている。矛盾しないこと。")
    ask = [
        "いまあなたの番です。卓の全員に向けて、1 回ぶんの発言を日本語で述べてください。",
        f"- {min_chars}〜{max_chars - 60} 文字程度。",
    ]
    if addressed and last is not None:
        ask.append(f"- 直前に {last.speaker} があなたに話しかけている。まずそれに答える。")
    elif last is not None:
        ask.append("- 直前の発言を踏まえて話す。人の話を無視して独白しない。")
    else:
        ask.append("- あなたが最初の発言者。自分の立場を述べ、他の人に情報を求める。")
    ask += [
        "- 役職や夜に見たことを明かすなら、相手の名前と内容をはっきり言う（曖昧に匂わせない）。",
        "- 誰かを疑うなら名前を挙げて理由を言う。誰かに聞きたいことがあれば名指しで聞く。",
        "- 「様子を見る」「情報を集めたい」のような中身のない言い回しは使わない。",
        "- 発言そのものだけを出力する。前置きや説明は付けない。",
    ]
    blocks.append("\n".join(ask))
    voice = rules.voice_hint(table, name)
    if voice:
        blocks.append(f"【口調の参考（内容ではなく言い回しだけ）】\n{voice}")
    if retry_note:
        blocks.append(f"【前回の発言が却下された理由】\n{retry_note}\nこれを直して言い直してください。")
    return "\n\n".join(blocks)


EXTRACT_SYSTEM = (
    "あなたはテーブルゲームの記録係です。発言を読み、話者が自分の役職と行動について"
    "何を主張したかを JSON に書き写します。真偽の判断はしません。"
)

NO_MENTION = "言及なし"


def extract_prompt(table: Table, rules: Ruleset, speaker: PlayerName, text: str) -> str:
    choices = rules.claim_choices(table, speaker)
    return "\n\n".join(
        [
            f"ゲームは {rules.title}。参加者は {', '.join(table.names)}。話者は {speaker}。",
            f"【場にある役職】\n{'、'.join(rules.deck_names(table))}",
            f"【欄の意味】\n{rules.claim_guide(table)}",
            f"【発言】\n{text}",
            "話者が**自分自身の**役職について述べたことを抜き出してください。\n"
            f"- role: 話者が名乗った自分の役職。役職に触れていなければ「{NO_MENTION}」、"
            f"明かさないと明言したなら「{SILENT}」。選べるのは {'、'.join([*choices['role'], NO_MENTION])}。\n"
            "- target / target2 / seen: 名乗った役職に応じた行動の内容。該当がなければ「なし」。\n"
            "- 他人の役職についての推測は書かない。話者が「私は〜」と言ったことだけを対象にする。",
        ]
    )


def extract_schema(table: Table, rules: Ruleset, speaker: PlayerName) -> dict:
    choices = rules.claim_choices(table, speaker)
    return {
        "type": "object",
        "properties": {
            "role": {"type": "string", "enum": [*choices["role"], NO_MENTION]},
            "target": {"type": "string", "enum": choices["target"]},
            "target2": {"type": "string", "enum": choices["target2"]},
            "seen": {"type": "string", "enum": choices["seen"]},
        },
        "required": ["role", "target", "target2", "seen"],
    }


def vote_prompt(
    table: Table,
    rules: Ruleset,
    name: PlayerName,
    options: list[str],
    rng: random.Random,
    *,
    runoff: bool,
) -> str:
    note = (
        f"決選投票です。{'、'.join(o for o in options)} のいずれかに投票してください。"
        if runoff
        else "話し合いは終わりました。GM の合図で全員が同時に 1 人を指差します。"
    )
    return "\n\n".join(
        [
            note,
            f"【あなたにとっての勝ち】\n{rules.stakes(table, name)}",
            f"【公開されている主張】\n{claims_table(table, rules, name)}",
            f"【これまでの会話】\n{transcript_text(table, name)}",
            "誰を指差すかを JSON で答えてください。\n"
            f"- vote: {', '.join(_shuffled(rng, options))} のいずれか\n"
            "- reason: 40 字以内の理由",
        ]
    )


def choice_prompt(table: Table, rules: Ruleset, step: Step, rng: random.Random) -> str:
    options = step.options or []
    blocks = [f"GM: {step.title}", step.instruction]
    if step.npc_hint:
        blocks.append(f"手がかり: {step.npc_hint}")
    if table.transcript:
        blocks.append(f"【公開されている主張】\n{claims_table(table, rules, step.actor or '')}")
        blocks.append(f"【これまでの会話】\n{transcript_text(table, step.actor or '')}")
    blocks.append(
        "JSON で答えてください。\n"
        f"- choice: {', '.join(_shuffled(rng, options))} のいずれか\n"
        "- reason: 40 字以内の理由"
    )
    return "\n\n".join(blocks)


def choice_schema(options: list[str], key: str = "choice") -> dict:
    return {
        "type": "object",
        "properties": {
            key: {"type": "string", "enum": list(options)},
            "reason": {"type": "string"},
        },
        "required": [key, "reason"],
    }
