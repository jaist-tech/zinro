"""プロンプト構築。

旧実装との違い:

* **ルールを実際に渡す。** 旧実装は ``RAG_INCLUDE_RULES = False`` で、
  コメントには「プロンプトに統合済み」とあったが ``SAY_PROMPT_TEMPLATE`` に
  ルールの記述はなく、NPC は独裁・狩人・吊人の挙動を知らないまま議論していた。
* **system と user を分ける。** 役職・戦略・ルールは system に置き、
  局面と指示だけを user に置く。同一メッセージに混ぜると、モデルは
  戦略文をそのまま復唱しやすい（旧実装が 20 以上の削除正規表現を
  必要としていた主因のひとつ）。
* **文脈の切り詰め方向を直す。** 旧実装は ``ctx[-MAX_RAG_CHARS:]`` と
  先頭から削っていたため、長くなると真っ先に【戦略】が消えて
  会話ログだけが残っていた。ここでは会話ログの側を古い方から削る。
"""

from __future__ import annotations

from .roles import Role
from .state import SILENT, SKIP, GameState, PlayerId
from .strategy import Guide

_ABILITY_NOTES: dict[Role, str] = {
    Role.DICTATOR: "独裁が処刑された場合、投票は無効になり、独裁が投票していた相手が代わりに処刑される。",
    Role.HUNTER: "誰も処刑されなかった場合、狩人が生存者 1 人を指名して処刑できる。",
    Role.HANGED_MAN: "吊人が処刑された場合、吊人の単独勝利となり他の全員が敗北する。",
    Role.SEER: "占いは夜に 1 回だけ行われ、対象が人狼かどうかだけが分かる。狂人と村長は白と出る。",
    Role.MADMAN: "狂人は人狼陣営だが、誰が人狼かは知らない。占われても白と出る。",
}


def rules_digest(state: GameState) -> str:
    """この対局に実際に関係するルールだけを列挙する。"""
    in_play = [*state.selected_roles, Role.MAYOR]
    names = "、".join(role.jp for role in in_play)

    lines = [
        "【ゲームルール】",
        f"- {len(state.players)} 人で 1 回だけ議論し、1 回だけ投票して 1 人を処刑する（ワンナイト人狼）。",
        "- 人狼による夜の襲撃はない。処刑は 1 回だけで、そこでゲームが終わる。",
        f"- この対局に出ている役職（各 1 枚）: {names}",
        "- 勝敗条件:",
    ]

    from .roles import Camp

    def _names(camp: Camp) -> str:
        return "・".join(role.jp for role in in_play if role.camp is camp)

    citizens = _names(Camp.CITIZEN)
    wolves = _names(Camp.WEREWOLF)
    if citizens:
        lines.append(f"  - 市民陣営（{citizens}）: 人狼を処刑すれば勝ち")
    if wolves:
        lines.append(f"  - 人狼陣営（{wolves}）: 人狼以外の誰かが処刑されれば勝ち")
    if Role.HANGED_MAN in in_play:
        lines.append("  - 吊人: 自分が処刑されれば単独勝利（他の全員が敗北）")

    abilities = [
        f"  - {role.jp}: {_ABILITY_NOTES[role]}"
        for role in in_play
        if role in _ABILITY_NOTES
    ]
    if abilities:
        lines.append("- 能力:")
        lines.extend(abilities)

    lines += [
        "- 同票の場合は同票者だけで決選投票を 1 回行う。それでも同票なら処刑なし。",
        "- 処刑なしで終わった場合、人狼が場にいれば人狼陣営の勝利。",
        "- 自分自身には投票できない。",
    ]
    return "\n".join(lines)


#: 投票の直前に、その役職にとって「勝ち」が何かを言い直す。
#: ルールは system に書いてあるが、票と勝利条件を結びつけるのは別の作業で、
#: 実際に狂人が自陣営の人狼へ投じ、吊人が他人に投じる事故が起きた。
_VOTE_STAKES: dict[Role, str] = {
    Role.WEREWOLF: (
        "あなたが処刑されると人狼陣営の負けです。"
        "自分以外に票が集まるように投票してください。"
    ),
    Role.MADMAN: (
        "人狼が処刑されるとあなたの負けです。誰が人狼かは分かりませんが、"
        "**人狼らしいと自分が思う相手には投票しない**のが有利です。"
        "人狼ではなさそうな相手に票を集めてください。"
    ),
    Role.HANGED_MAN: (
        "あなたは**自分が処刑されたときだけ**勝ちます。"
        "他人に投票しても勝利には近づきません。"
        "自分に票が集まる状況を作ることだけを考えてください。"
    ),
    Role.DICTATOR: (
        "人狼を処刑できれば勝ちです。なお、あなたが処刑された場合は"
        "**あなたの投票先が代わりに処刑される**ので、投票先は二重に重要です。"
    ),
    Role.SEER: "人狼を処刑できれば勝ちです。",
    Role.HUNTER: "人狼を処刑できれば勝ちです。",
    Role.VILLAGER: "人狼を処刑できれば勝ちです。",
    Role.MAYOR: "人狼を処刑できれば勝ちです。",
}


def vote_stakes(role: Role) -> str:
    return _VOTE_STAKES.get(role, "")


def claims_table(state: GameState, viewer: PlayerId) -> str:
    """公開されている CO と占い報告の一覧。"""
    rows = []
    for player in state.players:
        commitment = state.commitments[player]
        if not (commitment.co or commitment.claim):
            continue
        label = "私" if player == viewer else player
        parts = [f"{label}: CO={commitment.co or SILENT}"]
        if commitment.claim:
            parts.append(f"占い報告={commitment.claim.describe()}")
        if commitment.switched:
            # 後出し CO は許すが、隠さない。疑う材料として全員に見せる。
            previous = "→".join(commitment.co_history)
            parts.append(f"※以前は「{previous}」と名乗っていた")
        rows.append(" / ".join(parts))
    if not rows:
        return "（まだ誰も CO していません）"
    return "\n".join(rows)


def _transcript(state: GameState, budget: int) -> str:
    """会話ログを、**古い方から**落として予算に収める。"""
    lines = [u.as_log_line() for u in state.transcript]
    if not lines:
        return "（まだ発言はありません）"
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        total += len(line) + 1
        if total > budget and kept:
            break
        kept.append(line)
    return "\n".join(reversed(kept))


def system_prompt(
    state: GameState,
    player: PlayerId,
    guide: Guide,
    *,
    tactics_budget: int = 1800,
) -> str:
    role = state.roles[player]
    secrets = "\n".join(f"- {line}" for line in state.secret_lines(player))
    blocks = [
        f"あなたはワンナイト人狼のプレイヤー「{player}」です。",
        f"プレイヤーは {', '.join(state.players)} の {len(state.players)} 人です。",
        rules_digest(state),
        f"【あなたの正体】\n{role.jp}\n{secrets}",
    ]
    tactics = guide.tactics_brief(tactics_budget)
    if tactics:
        blocks.append(f"【あなたの戦略指針（参考）】\n{tactics}")
    blocks.append(
        "【厳守事項】\n"
        f"- あなたは「{player}」です。自分を指すときは必ず「私」と言い、"
        f"「{player}さん」と自分を三人称で呼ばない。\n"
        "- この指示文の見出し（【…】）や条件をそのまま出力に含めない。\n"
        "- 自分の正体や秘密情報を、戦略上明かすと決めた場合を除いて口に出さない。\n"
        "- 日本語だけで話す。"
    )
    return "\n\n".join(blocks)


def decide_prompt(
    state: GameState,
    player: PlayerId,
    round_no: int,
    total_rounds: int,
    choices: list[str],
    *,
    transcript_budget: int = 2400,
) -> str:
    options = ", ".join(sorted(state.alive - {player}))
    return "\n\n".join(
        [
            f"いまは発言ラウンド {round_no}/{total_rounds} です。",
            f"【公開されている主張】\n{claims_table(state, player)}",
            f"【これまでの発言】\n{_transcript(state, transcript_budget)}",
            (
                "この局面でのあなたの方針を JSON で答えてください。\n"
                f"- co: 名乗る役職。選べるのは {'、'.join(choices)} です。"
                "一度名乗ったら以降のラウンドで変えられません。\n"
                "- claim_target / claim_result: 占い師を名乗る場合の占い先と結果。"
                "占い師を名乗らないなら両方「なし」。\n"
                f"- suspect: 最も人狼だと思う相手（{options} のいずれか）\n"
                f"- vote: いま投票するなら誰か（{options}、または処刑なしなら {SKIP}）\n"
                "- reason: 80 字以内の日本語で、その判断の根拠"
            ),
        ]
    )


def speak_prompt(
    state: GameState,
    player: PlayerId,
    decision_line: str,
    reason: str,
    guide: Guide,
    *,
    min_chars: int,
    max_chars: int,
    transcript_budget: int = 2000,
    retry_note: str | None = None,
) -> str:
    voice = guide.voice_hint()
    blocks = [
        f"【これまでの発言】\n{_transcript(state, transcript_budget)}",
        f"あなたの方針はすでに確定しています。\n{decision_line}\n判断の根拠: {reason or '（なし）'}",
        (
            "この方針を、全員に向けた 1 回の発言として日本語で述べてください。\n"
            f"- {min_chars}〜{max_chars - 60} 文字程度\n"
            "- 一人称は「私」\n"
            "- 名乗る役職、占い報告があればその内容、投票先を必ず言葉に含める\n"
            "- 「様子を見る」「情報を集めたい」「慎重に判断したい」のような曖昧表現は使わない\n"
            "- 箇条書き・見出し・記号・英語は使わず、話し言葉の地の文だけで書く\n"
            "- 前置きや説明を付けず、発言そのものだけを出力する"
        ),
    ]
    if voice:
        blocks.append(f"【口調の参考（内容ではなく言い回しだけ真似る）】\n{voice}")
    if retry_note:
        blocks.append(f"【前回の出力が却下された理由】\n{retry_note}\nこれを直して書き直してください。")
    return "\n\n".join(blocks)


def revote_prompt(
    state: GameState, player: PlayerId, options: list[str], note: str
) -> str:
    blocks = [
        note,
        f"【あなたにとっての勝ち】\n{vote_stakes(state.roles[player])}",
        f"【公開されている主張】\n{claims_table(state, player)}",
        f"【これまでの発言】\n{_transcript(state, 2400)}",
    ]
    declared = state.commitments[player].declared_vote
    if declared and declared in options:
        blocks.append(
            f"あなたは直前の発言で「{declared} に投票する」と公言しています。\n"
            "特段の理由がなければそれを守ってください。"
            "変えるなら reason にその理由を書いてください。"
        )
    blocks.append(
        f"投票先を JSON で答えてください。選べるのは {', '.join(options)} だけです。\n"
        "- vote: 投票先\n- reason: 40 字以内の理由"
    )
    return "\n\n".join(blocks)


def target_prompt(
    state: GameState, player: PlayerId, options: list[str], task: str
) -> str:
    return "\n\n".join(
        [
            task,
            f"【公開されている主張】\n{claims_table(state, player)}",
            f"【これまでの発言】\n{_transcript(state, 1800)}",
            (
                f"JSON で答えてください。選べるのは {', '.join(options)} だけです。\n"
                "- target: 対象\n- reason: 40 字以内の理由"
            ),
        ]
    )


def answer_prompt(
    state: GameState,
    player: PlayerId,
    question: str,
    asker: PlayerId,
    *,
    min_chars: int,
    max_chars: int,
    retry_note: str | None = None,
) -> str:
    commitment = state.commitments[player]
    stance = f"CO={commitment.co or SILENT}"
    if commitment.claim:
        stance += f" / 占い報告={commitment.claim.describe()}"
    blocks = [
        f"【これまでの発言】\n{_transcript(state, 1800)}",
        f"【あなたがこれまで公言している立場】\n{stance}",
        f"{asker} からあなたへの質問:\n「{question}」",
        (
            "この質問に、その場の会話として日本語で答えてください。\n"
            f"- {min_chars}〜{max_chars - 80} 文字程度\n"
            "- 一人称は「私」\n"
            "- これまで公言している立場と矛盾しないこと\n"
            "- 戦略上明かさないと決めている情報は答えないが、"
            "「答えられない」だけで済ませず、相手の疑いをそらす言い方をする\n"
            "- 回答そのものだけを出力する"
        ),
    ]
    if retry_note:
        blocks.append(f"【前回の出力が却下された理由】\n{retry_note}\nこれを直して書き直してください。")
    return "\n\n".join(blocks)
