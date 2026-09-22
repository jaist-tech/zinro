"""変種 ``classic``: zinro 初版のワンナイト人狼。

5 人。7 役職から 4 枚を抽選し、村長 1 枚を足して全員に配る。中央にカードは
置かない。夜は占い師だけが動く。同票は決選投票、独裁者・狩人の能力、
吊人の単独勝利をそのまま引き継ぐ。
"""

from __future__ import annotations

import random
from collections import Counter
from itertools import chain
from pathlib import Path
from typing import Any

from ..core.ruleset import (
    TEAM_SOLO,
    TEAM_VILLAGE,
    TEAM_WOLF,
    Deal,
    Outcome,
    Resolution,
    RoleSpec,
    Ruleset,
    Step,
    StepResult,
)
from ..core.table import NOBODY, NONE, SILENT, Claim, PlayerName, RoleId, Seat, Table
from ..strategy import StrategyIndex

WEREWOLF = "werewolf"
MADMAN = "madman"
SEER = "seer"
HANGED = "hangedman"
DICTATOR = "dictator"
HUNTER = "hunter"
VILLAGER = "villager"
MAYOR = "mayor"

ROLES: dict[RoleId, RoleSpec] = {
    WEREWOLF: RoleSpec(
        WEREWOLF, "人狼", TEAM_WOLF,
        ability="能力なし。正体を隠し、人狼以外を処刑させれば勝ち。占われると「人狼」と出る。",
        brief="あなたは人狼です。人狼以外の誰かが処刑されれば人狼陣営の勝ちです。正体は隠してください。",
    ),
    MADMAN: RoleSpec(
        MADMAN, "狂人", TEAM_WOLF,
        ability="人狼陣営だが誰が人狼かは知らない。占われると「村人」と出る。",
        brief="あなたは狂人（人狼陣営）です。占われても村人と出ます。誰が人狼かは知りません。人狼以外を処刑させてください。",
    ),
    SEER: RoleSpec(
        SEER, "占い師", TEAM_VILLAGE,
        ability="夜に 1 人を占い、人狼かどうかを知る。狂人・吊人・村長は「村人」と出る。",
        brief="あなたは占い師です。夜に 1 人を占い、その人が人狼かどうかを知ります。",
        night_order=1,
    ),
    HANGED: RoleSpec(
        HANGED, "吊人", TEAM_SOLO,
        ability="自分が処刑されれば単独勝利。他の全員が敗北する。",
        brief="あなたは吊人です。あなた自身が処刑されれば単独勝利、他の全員が敗北します。",
    ),
    DICTATOR: RoleSpec(
        DICTATOR, "独裁者", TEAM_VILLAGE,
        ability="自分が処刑された場合、投票を無効にして自分が投票していた相手を処刑する。",
        brief="あなたは独裁者です。あなたが処刑された場合、投票は無効になり、あなたの投票先が代わりに処刑されます。",
    ),
    HUNTER: RoleSpec(
        HUNTER, "狩人", TEAM_VILLAGE,
        ability="誰も処刑されなかった場合にかぎり、1 人を指名して処刑できる。",
        brief="あなたは狩人です。誰も処刑されなかった場合にかぎり、あなたが 1 人を指名して処刑できます。",
    ),
    VILLAGER: RoleSpec(
        VILLAGER, "村人", TEAM_VILLAGE,
        ability="能力なし。",
        brief="あなたは村人です。特殊能力はありません。議論から人狼を見つけてください。",
    ),
    MAYOR: RoleSpec(
        MAYOR, "村長", TEAM_VILLAGE,
        ability="能力なし。常に場にいる 5 枚目のカード。",
        brief="あなたは村長です。特殊能力はなく、占われても村人と出ます。人狼の処刑を目指してください。",
    ),
}

CANDIDATES: tuple[RoleId, ...] = (WEREWOLF, MADMAN, SEER, HANGED, DICTATOR, HUNTER, VILLAGER)

#: ``combos_4`` のディレクトリ名・ファイル名で使われている表記。
CORPUS_TOKEN: dict[RoleId, str] = {
    WEREWOLF: "人狼", MADMAN: "狂人", SEER: "占い", HANGED: "吊人",
    DICTATOR: "独裁", HUNTER: "狩人", VILLAGER: "村人", MAYOR: "村長",
}

SEEN_WOLF = "人狼"
SEEN_VILLAGE = "村人"
#: ここからの後出し CO は許す。黒出しされた人狼が占い師を騙るのは定石。
WEAK_CLAIMS = frozenset({"村人", "村長", SILENT})

_STAKES: dict[RoleId, str] = {
    WEREWOLF: "あなたが処刑されると人狼陣営の負けです。自分以外に票が集まるように投票してください。",
    MADMAN: "人狼が処刑されるとあなたの負けです。誰が人狼かは分かりませんが、人狼らしいと思う相手には投票しないのが有利です。",
    HANGED: "あなたは自分が処刑されたときだけ勝ちます。他人に投票しても勝利には近づきません。",
    DICTATOR: "人狼を処刑できれば勝ちです。あなたが処刑された場合はあなたの投票先が代わりに処刑されるので、投票先は二重に重要です。",
}


def parse_role(name: str) -> RoleId:
    """日本語名・コーパス表記・内部 id のどれでも受け付ける。"""
    key = name.strip()
    for role, spec in ROLES.items():
        if key in (role, spec.name, CORPUS_TOKEN[role]):
            return role
    raise ValueError(f"未知の役職名: {name!r}")


class ClassicRuleset(Ruleset):
    id = "classic"
    title = "ワンナイト人狼（zinro 初版）"
    roles = ROLES
    seats = 5

    def __init__(self, options: dict[str, Any] | None = None, root: Path | None = None) -> None:
        super().__init__(options)
        self._corpus = StrategyIndex(root)

    # ---------------------------------------------------------------- 配役
    def deal(self, rng: random.Random, seats: tuple[Seat, ...]) -> Deal:
        if len(seats) != self.seats:
            raise ValueError(f"この変種は {self.seats} 人専用です")
        human_role = self.options.get("human_role")
        human_role = parse_role(human_role) if human_role else None

        fixed = self.options.get("roles")
        if fixed:
            chosen = [parse_role(n) for n in fixed]
            if len(chosen) != 4 or len(set(chosen)) != 4 or MAYOR in chosen:
                raise ValueError("役職は村長を除く 4 種類を重複なく指定してください")
        else:
            required: list[RoleId] = []
            if self.options.get("guarantee_wolf", True):
                required.append(WEREWOLF)
            if human_role and human_role is not MAYOR and human_role not in required:
                required.append(human_role)
            pool = [r for r in CANDIDATES if r not in required]
            chosen = [*required, *rng.sample(pool, 4 - len(required))]

        deck = [*chosen, MAYOR]
        names = [s.name for s in seats]
        human = next((s.name for s in seats if s.is_human), None)
        cards: dict[PlayerName, RoleId] = {}
        if human_role is not None:
            if human is None:
                raise ValueError("人間の座席がないのに役職の希望が指定されています")
            if human_role not in deck:
                raise ValueError(f"{ROLES[human_role].name} はこの対局の役職に含まれていません")
            deck.remove(human_role)
            cards[human] = human_role
            names.remove(human)
        rng.shuffle(deck)
        cards.update(zip(names, deck))
        return Deal(cards={n: cards[n] for n in (s.name for s in seats)})

    def deck_names(self, table: Table) -> list[str]:
        order = {r: i for i, r in enumerate((*CANDIDATES, MAYOR))}
        return [ROLES[r].name for r in sorted(table.dealt.values(), key=order.get)]

    # ---------------------------------------------------------------- 説明
    def rules_text(self, table: Table) -> str:
        in_play = sorted(set(table.dealt.values()), key=list(ROLES).index)
        names = "、".join(ROLES[r].name for r in in_play)
        lines = [
            "【ゲームルール】",
            f"- {len(table.seats)} 人で 1 回だけ議論し、1 回だけ投票して 1 人を処刑する。中央にカードはなく、全員の役職の集合は公開情報。",
            "- 人狼による夜の襲撃はない。処刑は 1 回だけで、そこでゲームが終わる。",
            f"- この対局に出ている役職（各 1 枚）: {names}",
            "- 勝敗条件:",
            "  - 市民陣営: 人狼を処刑すれば勝ち",
            "  - 人狼陣営（人狼・狂人）: 人狼以外の誰かが処刑されれば勝ち。処刑なしも人狼陣営の勝ち",
        ]
        if HANGED in in_play:
            lines.append("  - 吊人: 自分が処刑されれば単独勝利（他の全員が敗北）")
        abilities = [f"  - {ROLES[r].name}: {ROLES[r].ability}" for r in in_play if r in (SEER, DICTATOR, HUNTER, MADMAN, HANGED)]
        if abilities:
            lines.append("- 能力:")
            lines.extend(abilities)
        lines += [
            "- 投票は同時に行う。最多票が 2 人以上で並んだ場合は、その候補だけで決選投票を 1 回行う。それでも同票なら処刑なし。",
            "- 「処刑なし」にも投票できる。自分自身には投票できない。",
            "- 場に出ていない役職は名乗れない。名乗った特殊役職を後で取り消したり別の役職に乗り換えたりはできない。",
        ]
        return "\n".join(lines)

    # ---------------------------------------------------------------- 夜
    def night_steps(self, table: Table) -> list[Step]:
        seers = table.holders(SEER, dealt=True)
        if not seers:
            return []
        seer = seers[0]
        options = table.others(seer)

        def apply(t: Table, choice: str | None) -> StepResult:
            target = choice if choice in options else options[0]
            seen = SEEN_WOLF if t.cards[target] == WEREWOLF else SEEN_VILLAGE
            fact = t.tell(
                seer,
                f"私は {target} を占った。結果は「{seen}」だった。",
                step="seer",
                target=target,
                seen=seen,
            )
            return StepResult(facts=[fact], announce=["占い師は目を閉じてください。"])

        return [
            Step(
                id="seer",
                actor=seer,
                title="占い師は目を開けてください。占いたい相手を指差してください。",
                instruction="占う相手を選んでください。",
                options=options,
                apply=apply,
                npc_hint="まだ何の情報もない。最も情報価値が高いと思う相手を選ぶ。",
            )
        ]

    # ---------------------------------------------------------------- 主張
    def claim_choices(self, table: Table, name: PlayerName) -> dict[str, list[str]]:
        roles = list(dict.fromkeys(self.deck_names(table)))
        return {
            "role": [*roles, SILENT],
            "target": [*table.others(name), NONE],
            "target2": [NONE],
            "seen": [SEEN_WOLF, SEEN_VILLAGE, NONE],
        }

    def claim_guide(self, table: Table) -> str:
        return (
            "占い師を名乗るなら target に占った相手、seen にその結果（人狼か村人）。"
            "占い師以外を名乗る、または黙秘するなら target・target2・seen はすべて「なし」。"
        )

    def normalize_claim(self, table: Table, name: PlayerName, claim: Claim) -> Claim:
        if claim.role != ROLES[SEER].name:
            return Claim(role=claim.role)
        return Claim(role=claim.role, target=claim.target, seen=claim.seen)

    def describe_claim(self, claim: Claim) -> str:
        if claim.silent:
            return "役職を明かしていない"
        if claim.role == ROLES[SEER].name and claim.target != NONE:
            return f"占い師と名乗り、{claim.target} を占って「{claim.seen}」と報告"
        return f"{claim.role}と名乗る"

    def check_claim(self, table: Table, name: PlayerName, claim: Claim) -> list[str]:
        reasons: list[str] = []
        choices = self.claim_choices(table, name)
        seer_name = ROLES[SEER].name
        if claim.role not in choices["role"]:
            reasons.append(f"「{claim.role}」はこの対局に存在しない役職です")

        prior = table.current_claim(name)
        if prior and prior.role not in WEAK_CLAIMS and claim.role != prior.role:
            reasons.append(
                f"あなたは既に「{prior.role}」を名乗っています。"
                "名乗った特殊役職を変えたり取り消したりはできません"
            )

        if claim.role == seer_name:
            if claim.target == NONE or claim.seen == NONE:
                reasons.append("占い師を名乗るなら、占った相手と結果を必ず述べてください")
            elif claim.target not in table.others(name) or claim.seen not in (SEEN_WOLF, SEEN_VILLAGE):
                reasons.append("占い先か結果が不正です")
            if prior and prior.role == seer_name and (prior.target, prior.seen) != (claim.target, claim.seen):
                reasons.append(f"あなたは既に「{self.describe_claim(prior)}」と述べています。報告内容を変えないでください")

        fact = table.fact(name, "seer")
        if table.dealt[name] == SEER and fact is not None:
            if claim.role != seer_name:
                reasons.append("あなたは本物の占い師です。占い師として名乗り、実際の結果を報告してください")
            elif (claim.target, claim.seen) != (fact.data["target"], fact.data["seen"]):
                reasons.append(
                    f"あなたの実際の占い結果は「{fact.data['target']} は {fact.data['seen']}」です。これと違う報告はできません"
                )
        return reasons

    # ---------------------------------------------------------------- 投票
    def vote_options(self, table: Table, name: PlayerName, restrict: tuple[PlayerName, ...] = ()) -> list[str]:
        if restrict:
            return [n for n in restrict if n != name] or [NOBODY]
        return [*table.others(name), NOBODY]

    def resolve(self, table: Table, ballots: dict[PlayerName, str], *, runoff: bool = False) -> Resolution:
        counts = Counter(ballots.values())
        tally = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
        if not counts:
            return Resolution(tally, (), ["票がありません。処刑はありません。"])
        top_count = max(counts.values())
        top = [k for k, n in counts.items() if n == top_count]

        if len(top) == 1 and top[0] != NOBODY:
            res = Resolution(tally, (top[0],), [f"{top[0]} が最多の {top_count} 票で処刑されます。"])
        elif len(top) == 1:
            res = Resolution(tally, (), ["「処刑なし」が最多票でした。処刑はありません。"])
        else:
            tied = tuple(sorted(k for k in top if k != NOBODY))
            if len(tied) >= 2 and not runoff:
                return Resolution(tally, (), [f"{'、'.join(tied)} が同票です。この候補だけで決選投票を行います。"], runoff=tied)
            res = Resolution(tally, (), ["決選投票でも同票でした。処刑はありません。" if runoff else "同票でした。処刑はありません。"])

        if res.eliminated and table.cards[res.eliminated[0]] == DICTATOR:
            dictator = res.eliminated[0]
            # 独裁者の投票先は本投票の票。決選投票は候補が絞られているので使わない。
            target = table.ballots.get(dictator, NOBODY)
            if target == NOBODY:
                res = Resolution(tally, (), [*res.lines, f"{dictator} は独裁者でした。投票は無効になります。独裁者は「処刑なし」に投じていたため、処刑はありません。"])
            else:
                res = Resolution(tally, (target,), [*res.lines, f"{dictator} は独裁者でした。投票は無効になり、独裁者が投じていた {target} が代わりに処刑されます。"])

        if not res.eliminated:
            hunters = table.holders(HUNTER)
            if hunters:
                res.followup = self._hunter_step(table, hunters[0], res)
        return res

    def _hunter_step(self, table: Table, hunter: PlayerName, base: Resolution) -> Step:
        options = table.others(hunter)

        def apply(t: Table, choice: str | None) -> StepResult:
            target = choice if choice in options else options[0]
            final = Resolution(base.tally, (target,), [*base.lines, f"狩人 {hunter} の指名により {target} が処刑されます。"])
            return StepResult(announce=[f"狩人 {hunter} が {target} を指差しました。"], resolution=final)

        return Step(
            id="hunter",
            actor=hunter,
            title="誰も処刑されませんでした。狩人は名乗り出て、処刑する相手を 1 人指差してください。",
            instruction="狩人の能力で処刑する相手を選んでください。",
            options=options,
            apply=apply,
            npc_hint="人狼だと思う相手を選ぶ。",
        )

    def outcome(self, table: Table, resolution: Resolution) -> Outcome:
        dead = set(resolution.eliminated)
        team = lambda t: tuple(n for n in table.names if self.team_of(table, n) == t)
        hanged_dead = [n for n in dead if table.cards[n] == HANGED]
        if hanged_dead:
            return Outcome("吊人の単独勝利", f"{hanged_dead[0]}（吊人）が処刑されたため、吊人だけが勝利。", tuple(hanged_dead))
        wolves = table.holders(WEREWOLF)
        wolf_dead = [n for n in dead if table.cards[n] == WEREWOLF]
        if wolf_dead:
            return Outcome("市民陣営の勝利", f"{wolf_dead[0]}（人狼）を処刑した。", team(TEAM_VILLAGE))
        if wolves:
            if dead:
                victim = next(iter(dead))
                detail = f"人狼ではない {victim}（{ROLES[table.cards[victim]].name}）を処刑してしまった。"
            else:
                detail = "人狼を処刑できなかった。"
            return Outcome("人狼陣営の勝利", detail, team(TEAM_WOLF))
        return Outcome("市民陣営の勝利", "人狼のいない平和な村だった。", team(TEAM_VILLAGE))

    # ---------------------------------------------------------------- 助言
    def _guide(self, table: Table, name: PlayerName):
        combo = [CORPUS_TOKEN[r] for r in table.dealt.values() if r != MAYOR]
        return self._corpus.guide(combo, CORPUS_TOKEN[table.dealt[name]])

    def strategy_hint(self, table: Table, name: PlayerName) -> str:
        return self._guide(table, name).tactics_brief()

    def voice_hint(self, table: Table, name: PlayerName) -> str:
        return self._guide(table, name).voice_hint()

    def stakes(self, table: Table, name: PlayerName) -> str:
        return _STAKES.get(table.dealt[name], "人狼を処刑できれば勝ちです。")
