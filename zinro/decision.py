"""NPC の「決定」を構造化データとして扱う層。

旧実装は日本語の発言テキストから正規表現で投票先を読み取っていた。
その fallback は ``\\b(A|B|C|D|USER)\\b`` だが、Python の ``\\w`` は
Unicode 対応なので「Bさん」の ``さ`` も単語文字と判定され、``\\bB\\b`` は
**マッチしない**。結果として ``<vote>`` タグが出なかった場合の投票先は
``random.choice`` に落ちていた（実測: 8 回中 0 回しか正解しない）。

ここでは JSON Schema でモデルの出力形式を強制し、Python 側でルール適合性を
検証する。台詞生成は検証済みの決定を「言い換える」だけの工程になるので、
日本語の出来が勝敗に影響しなくなる。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .roles import Role
from .state import SILENT, SKIP, Claim, Commitment, GameState, PlayerId

NONE_SENTINEL = "なし"
RESULT_CHOICES = (Role.WEREWOLF.jp, Role.VILLAGER.jp)


class DecisionRejected(ValueError):
    """ルール違反。理由をモデルに返して再生成させる。"""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__(" / ".join(reasons))
        self.reasons = reasons


@dataclass(slots=True, frozen=True)
class Decision:
    co: str
    claim: Claim | None
    suspect: PlayerId
    vote: str
    reason: str

    @property
    def claims_seer(self) -> bool:
        return self.co == Role.SEER.jp

    def describe(self) -> str:
        parts = [f"CO={self.co}"]
        if self.claim:
            parts.append(f"占い報告={self.claim.describe()}")
        parts.append(f"最有力候補={self.suspect}")
        parts.append(f"投票={self.vote}")
        return " / ".join(parts)


# ---------------------------------------------------------------- スキーマ
def co_choices(state: GameState) -> list[str]:
    """CO として名乗れる役職名。

    ワンナイト人狼では場に入っている役職の集合は公開情報なので、
    その中から（あるいは黙秘を）選ばせる。場に無い役職を名乗らせると
    即座に嘘だと分かってしまい、議論が成立しない。
    """
    names = [role.jp for role in state.selected_roles]
    if Role.MAYOR not in state.selected_roles:
        names.append(Role.MAYOR.jp)
    return [*dict.fromkeys(names), SILENT]


def decision_schema(state: GameState, player: PlayerId) -> dict[str, Any]:
    others = sorted(state.alive - {player})
    return {
        "type": "object",
        "properties": {
            "co": {"type": "string", "enum": co_choices(state)},
            "claim_target": {"type": "string", "enum": [*others, NONE_SENTINEL]},
            "claim_result": {
                "type": "string",
                "enum": [*RESULT_CHOICES, NONE_SENTINEL],
            },
            "suspect": {"type": "string", "enum": others},
            "vote": {"type": "string", "enum": [*others, SKIP]},
            "reason": {"type": "string"},
        },
        "required": ["co", "claim_target", "claim_result", "suspect", "vote", "reason"],
    }


def vote_schema(state: GameState, player: PlayerId, options: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "vote": {"type": "string", "enum": options},
            "reason": {"type": "string"},
        },
        "required": ["vote", "reason"],
    }


def target_schema(options: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": options},
            "reason": {"type": "string"},
        },
        "required": ["target", "reason"],
    }


# ---------------------------------------------------------------- 検証
def parse_decision(
    payload: dict[str, Any], state: GameState, player: PlayerId
) -> Decision:
    """JSON をルール検証したうえで ``Decision`` にする。

    違反があれば ``DecisionRejected`` を投げ、呼び出し側が理由付きで
    1 回だけ再生成させる。
    """
    reasons: list[str] = []
    others = set(state.alive - {player})
    role = state.roles[player]
    prior: Commitment = state.commitments[player]

    co = str(payload.get("co") or SILENT).strip()
    if co not in co_choices(state):
        reasons.append(f"CO {co!r} は場に存在しない役職です")
        co = prior.co or SILENT

    # 旧実装はラウンド間の一貫性を検査していなかった。ただし完全に固定すると、
    # 黒出しされた人狼が占い師を騙って対抗 CO する定石が打てなくなる
    # （実際の対局で人狼が反撃できず弱くなるのを確認した）。
    # ``村人``/``黙秘`` からの後出し CO だけを許し、乗り換えと撤回は却下する。
    if prior.co is not None and co != prior.co and not prior.is_weak:
        reasons.append(
            f"あなたは既に「{prior.co}」を CO しています。"
            "名乗った特殊役職を変えたり取り消したりはできません"
        )
        co = prior.co

    claim: Claim | None = None
    target = str(payload.get("claim_target") or NONE_SENTINEL).strip()
    result = str(payload.get("claim_result") or NONE_SENTINEL).strip()
    if co == Role.SEER.jp:
        if target == NONE_SENTINEL or result == NONE_SENTINEL:
            reasons.append("占い師を CO するなら占い先と結果を必ず述べてください")
        elif target == player:
            reasons.append("自分自身を占い対象として報告できません")
        elif target not in others:
            reasons.append(f"{target!r} は占い対象になりません")
        else:
            claim = Claim(target=target, result=result)
    elif target != NONE_SENTINEL:
        # 占い師 CO なしに占い結果を語るのは筋が通らないので黙って捨てる。
        claim = None

    # 本物の占い師は結果を偽らない。展示としても、真占い師が嘘をつくと
    # 議論が破綻して観客が追えなくなる。
    if role is Role.SEER and state.divination is not None:
        truth = Claim(
            target=state.divination.target, result=state.divination.seen
        )
        if co != Role.SEER.jp:
            reasons.append("あなたは本物の占い師です。占い師として CO してください")
            co = Role.SEER.jp
            claim = truth
        elif claim != truth:
            reasons.append(
                f"あなたの実際の占い結果は「{truth.describe()}」です。"
                "これと違う報告はできません"
            )
            claim = truth

    # 本物ではない役職が占い師を騙るのは正当な戦術なので許可する。
    if prior.claim and claim and claim != prior.claim:
        reasons.append(
            f"あなたは既に「{prior.claim.describe()}」と報告しています。"
            "報告内容を変えないでください"
        )
        claim = prior.claim

    suspect = str(payload.get("suspect") or "").strip()
    if suspect not in others:
        reasons.append(f"最有力候補 {suspect!r} は生存者ではありません")
        suspect = ""

    vote = str(payload.get("vote") or "").strip()
    if vote != SKIP and vote not in others:
        reasons.append(f"投票先 {vote!r} は自分以外の生存者か SKIP でなければなりません")
        vote = ""

    reason = str(payload.get("reason") or "").strip()

    if reasons:
        raise DecisionRejected(reasons)

    return Decision(co=co, claim=claim, suspect=suspect, vote=vote, reason=reason)


# ---------------------------------------------------------------- 決定論的な代替
def fallback_decision(
    state: GameState, player: PlayerId, rng: random.Random
) -> Decision:
    """LLM が使える決定を返せなかった場合の、必ずルールに適合する手。

    旧実装の代替値は ``"様子を見ています。"`` という**プロンプトが
    「絶対禁止」と明示している表現**で、しかも会話ログに残って後続の
    ラウンドを汚染していた。ここでは役職に応じた妥当な一手を組み立てる。
    """
    role = state.roles[player]
    prior = state.commitments[player]
    others = sorted(state.alive - {player})

    co = prior.co
    claim = prior.claim

    if co is None:
        if role is Role.SEER:
            co = Role.SEER.jp
        elif role in (Role.HUNTER, Role.DICTATOR, Role.VILLAGER, Role.MAYOR):
            co = role.jp
        else:
            # 人狼・狂人・吊人は素直に名乗らない。村人を装うのが定石。
            co = Role.VILLAGER.jp if Role.VILLAGER in state.selected_roles else SILENT

    if role is Role.SEER and state.divination is not None:
        claim = Claim(state.divination.target, state.divination.seen)

    vote = _heuristic_vote(state, player, rng)
    suspect = vote if vote != SKIP else rng.choice(others)

    return Decision(
        co=co,
        claim=claim if co == Role.SEER.jp else None,
        suspect=suspect,
        vote=vote,
        reason="（自動判断）",
    )


def _heuristic_vote(state: GameState, player: PlayerId, rng: random.Random) -> PlayerId:
    """公開情報だけから妥当な投票先を選ぶ。"""
    others = sorted(state.alive - {player})
    role = state.roles[player]

    black_calls = [
        (accuser, c.claim.target)
        for accuser, c in state.commitments.items()
        if c.claim and c.claim.result == Role.WEREWOLF.jp
    ]
    seer_claimants = [
        p for p, c in state.commitments.items() if c.co == Role.SEER.jp and p != player
    ]

    if role is Role.WEREWOLF or role is Role.MADMAN:
        # 自分が黒出しされているなら、告発者を吊りにいく。
        accusers = [a for a, t in black_calls if t == player and a in others]
        if accusers:
            return accusers[0]
        if seer_claimants:
            return seer_claimants[0]
    elif role is Role.HANGED_MAN:
        # 自分に票が集まるよう、最も無害そうな相手へ投じて場を割る。
        return rng.choice(others)
    else:
        if state.divination and state.divination.seer == player:
            if state.divination.seen == Role.WEREWOLF.jp:
                return state.divination.target
            pool = [p for p in others if p != state.divination.target]
            if pool:
                return rng.choice(pool)
        blacks = [t for _, t in black_calls if t in others]
        if blacks:
            return blacks[0]

    return rng.choice(others)
