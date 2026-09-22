"""変種 ``onuw``: ワンナイト人狼（日本版の標準ルール）。

人数より 2 枚多いカードを使い、余りは中央に伏せる。だから人狼が 1 人も
いない夜がある。標準の山札は人狼 2・占い師 1・怪盗 1・残り村人。怪盗が
カードを動かすので、朝の時点で自分のカードが変わっている人がいる。
勝敗は朝の時点のカードで決まる。

いたずら者・酔っ払い・不眠症者・下っ端・狩人は海外版（One Night Ultimate
Werewolf）の役職で、山札に足せば使えるが既定には入れない。

投票は全員同時。最多票が処刑され、同数なら全員。誰も 2 票以上を得なければ
処刑なし。決選投票はない。
"""

from __future__ import annotations

import random
import re
from collections import Counter
from itertools import combinations, combinations_with_replacement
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
from ..core.table import (
    NONE,
    SILENT,
    Claim,
    PlayerName,
    RoleId,
    Seat,
    Table,
    center_index,
    center_label,
)

WEREWOLF = "werewolf"
MINION = "minion"
SEER = "seer"
ROBBER = "robber"
TROUBLEMAKER = "troublemaker"
DRUNK = "drunk"
INSOMNIAC = "insomniac"
VILLAGER = "villager"
TANNER = "tanner"
HUNTER = "hunter"

ROLES: dict[RoleId, RoleSpec] = {
    WEREWOLF: RoleSpec(
        WEREWOLF, "人狼", TEAM_WOLF,
        ability="夜に人狼同士で顔を確認する。人狼が 1 人だけなら中央のカードを 1 枚見てよい。",
        brief="あなたは人狼です。人狼が誰も処刑されなければ人狼陣営の勝ちです。正体は隠してください。",
        night_order=1,
    ),
    MINION: RoleSpec(
        MINION, "下っ端", TEAM_WOLF,
        ability="夜に誰が人狼かを知る（人狼は下っ端を知らない）。人狼陣営。自分が処刑されても、人狼が処刑されなければ勝ち。",
        brief="あなたは下っ端（人狼陣営）です。人狼が処刑されなければ勝ちで、あなた自身が処刑されても構いません。人狼を守ってください。",
        night_order=2,
    ),
    SEER: RoleSpec(
        SEER, "占い師", TEAM_VILLAGE,
        ability="夜に他の 1 人のカードを見るか、中央のカードを 2 枚見る。",
        brief="あなたは占い師です。夜に他の 1 人のカードか、中央の 2 枚を見ます。",
        night_order=3,
    ),
    ROBBER: RoleSpec(
        ROBBER, "怪盗", TEAM_VILLAGE,
        ability="夜に他の 1 人と自分のカードを交換し、新しい自分のカードを見る。交換しなくてもよい。",
        brief="あなたは怪盗です。夜に他の 1 人とカードを交換して、新しい自分のカードを確認できます。",
        night_order=4,
    ),
    TROUBLEMAKER: RoleSpec(
        TROUBLEMAKER, "いたずら者", TEAM_VILLAGE,
        ability="夜に他の 2 人のカードを入れ替える。中身は見ない。",
        brief="あなたはいたずら者です。夜に他の 2 人のカードを入れ替えます。中身は見ません。",
        night_order=5,
    ),
    DRUNK: RoleSpec(
        DRUNK, "酔っ払い", TEAM_VILLAGE,
        ability="夜に自分のカードを中央の 1 枚と交換する。新しいカードは見ない。",
        brief="あなたは酔っ払いです。夜に自分のカードを中央の 1 枚と交換しますが、新しいカードは見られません。",
        night_order=6,
    ),
    INSOMNIAC: RoleSpec(
        INSOMNIAC, "不眠症者", TEAM_VILLAGE,
        ability="夜の最後に自分のカードを確認する。",
        brief="あなたは不眠症者です。夜の最後に、自分のカードがいま何かを確認します。",
        night_order=7,
    ),
    VILLAGER: RoleSpec(
        VILLAGER, "村人", TEAM_VILLAGE,
        ability="能力なし。",
        brief="あなたは村人です。特殊能力はありません。",
    ),
    TANNER: RoleSpec(
        TANNER, "吊人", TEAM_SOLO,
        ability="自分が処刑されることだけを目指す。処刑されれば単独勝利。",
        brief="あなたは吊人です。あなた自身が処刑されたときだけ勝ちます。",
    ),
    HUNTER: RoleSpec(
        HUNTER, "狩人", TEAM_VILLAGE,
        ability="自分が処刑された場合、自分が指差していた相手も処刑される。",
        brief="あなたは狩人です。あなたが処刑された場合、あなたが指差した相手も一緒に処刑されます。",
    ),
}

ORDER: dict[RoleId, int] = {r: i for i, r in enumerate(ROLES)}

#: 既定の山札。日本版ワンナイト人狼の標準構成: 人狼 2・占い師 1・怪盗 1、残りは村人。
#: 人数 + 2 枚を使い、余った 2 枚が中央に伏せられる。
DEFAULT_DECK: str = "人狼2 占い師1 怪盗1 村人3"
#: 山札のプリセット。``--option deck=標準`` のように名前でも指定できる。
DECK_PRESETS: dict[str, str] = {
    "標準": DEFAULT_DECK,
    "怪盗なし": "人狼2 占い師1 村人4",
    "吊人入り": "人狼2 占い師1 怪盗1 村人2 吊人1",
}
#: 夜にカードを動かす役職。これが山札にあると、朝の自分のカードは配られたときと違いうる。
MOVERS: tuple[RoleId, ...] = (ROBBER, TROUBLEMAKER, DRUNK)

_COUNT = re.compile(r"^(.+?)\s*[×x*]?\s*(\d*)$")


def parse_deck(spec: str | list[str] | tuple[str, ...]) -> list[RoleId]:
    """山札の指定を役職 id の列にする。

    受け付ける形:
    * プリセット名: ``"標準"``
    * 役職と枚数: ``"人狼2 占い師1 怪盗1 村人3"``（区切りは空白・読点・カンマ、枚数は省略可、``×2`` でもよい）
    * 名前の列: ``["人狼", "人狼", "占い師", ...]``（要素に枚数を付けてもよい）
    """
    if isinstance(spec, str):
        if spec.strip() in DECK_PRESETS:
            spec = DECK_PRESETS[spec.strip()]
        tokens = [t for t in re.split(r"[\s,、，]+", spec.strip()) if t]
    else:
        tokens = [str(t).strip() for t in spec if str(t).strip()]
    deck: list[RoleId] = []
    for token in tokens:
        match = _COUNT.match(token)
        if not match:
            raise ValueError(f"山札の指定が読めません: {token!r}")
        name, count = match.group(1), match.group(2)
        deck.extend([parse_role(name)] * (int(count) if count else 1))
    if not deck:
        raise ValueError("山札が空です")
    return deck


def describe_deck(deck: list[RoleId]) -> str:
    """``人狼2 占い師1 …`` の形に戻す。"""
    counts: dict[RoleId, int] = {}
    for r in deck:
        counts[r] = counts.get(r, 0) + 1
    return " ".join(f"{ROLES[r].name}{n}" for r, n in sorted(counts.items(), key=lambda kv: ORDER[kv[0]]))


WEAK_CLAIMS = frozenset({"村人", SILENT})

_HINTS: dict[RoleId, str] = {
    WEREWOLF: (
        "- 仲間の人狼を知っている。仲間が疑われたら、露骨でない形で庇う。\n"
        "- 村人陣営の役職を騙るのが基本。怪盗や占い師を名乗って偽の情報を出し、本物と対立させる。\n"
        "- 唯一の人狼で中央を見たなら、その役職を名乗るのが最も安全（本物はいない）。\n"
        "- 人狼が処刑されなければ勝ち。票が別の誰かに集まる流れを作る。"
    ),
    MINION: (
        "- 誰が人狼かを知っている。人狼は自分を知らないので、露骨に庇うと共倒れになる。\n"
        "- 自分が処刑されても勝てる。疑いを自分に引きつけて人狼から票を逃がすのが有効。\n"
        "- 人狼がいない（中央にある）なら、自分以外の誰かが処刑されれば勝ち。"
    ),
    SEER: (
        "- 見たものをそのまま報告する。人狼を見たなら早く言う。中央を見たなら、その役職は場にいない（あるいは動いた）という強い情報になる。\n"
        "- 偽の占い師が現れるのは当然。相手の報告と他の人の証言の矛盾を突く。"
    ),
    ROBBER: (
        "- 交換で見た新しいカードが自分の陣営。人狼を取ったなら今は人狼で、正直に言えば処刑される。\n"
        "- 村人陣営のカードを取ったなら「誰と交換して何になったか」を言うだけで、相手の元の役職を確定できる強い情報。"
    ),
    TROUBLEMAKER: (
        "- 誰と誰を入れ替えたかを言うと、その 2 人の役職主張が入れ替わるはずなので嘘が見える。\n"
        "- 入れ替えた相手が人狼を名乗る筋合いはない。主張の食い違いを整理する。"
    ),
    DRUNK: (
        "- 自分が今何者か分からない。中央から取ったカードが人狼の可能性もある。\n"
        "- 正直に言うと自分に票が集まりやすい。場の情報を集めて、自分が人狼になった確率を見積もる。"
    ),
    INSOMNIAC: (
        "- 自分の最終的なカードを知っている。変わっていれば怪盗かいたずら者が動いた証拠。\n"
        "- 変わっていなければ、自分を対象にしたと主張する人は嘘。"
    ),
    VILLAGER: (
        "- 情報を持たない。役職者の主張を聞き、矛盾を探す。\n"
        "- 誰も人狼らしくないなら、人狼が中央にある可能性を口に出し、票を散らして処刑なしを狙う。"
    ),
    TANNER: (
        "- 自分に票を集めたいが、露骨に「私を吊れ」と言うと逆に吊られない。\n"
        "- 怪しい振る舞いを自然に見せる。人狼を名乗るのは一手だが、本物の人狼に否定される。"
    ),
    HUNTER: (
        "- 自分が処刑されても、指差した相手を道連れにできる。人狼だと思う相手を指差す。\n"
        "- そのことを公言すれば、自分に票を集める動機は人狼側に無くなる。"
    ),
}


def parse_role(name: str) -> RoleId:
    key = name.strip()
    for role, spec in ROLES.items():
        if key in (role, spec.name):
            return role
    raise ValueError(f"未知の役職名: {name!r}")


def _pair(a: str, b: str) -> str:
    return f"{a}と{b}"


def _split_pair(label: str) -> tuple[str, str] | None:
    if "と" not in label:
        return None
    a, _, b = label.partition("と")
    return a, b


class OneNightRuleset(Ruleset):
    id = "onuw"
    title = "ワンナイト人狼（標準ルール）"
    roles = ROLES

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        super().__init__(options)
        self.seats = int(self.options.get("seats", 5))
        self.deck: list[RoleId] = parse_deck(self.options.get("deck") or DEFAULT_DECK)
        # 中央の枚数は山札から決まる。標準は人数 + 2 枚。
        self.center_count = len(self.deck) - self.seats
        if self.center_count < 0:
            raise ValueError(
                f"カードが足りません。座席 {self.seats} 人に対して {len(self.deck)} 枚"
                f"（{describe_deck(self.deck)}）。人数 + 2 枚が標準です"
            )
        if WEREWOLF not in self.deck:
            raise ValueError("山札に人狼が 1 枚もありません")

    # ---------------------------------------------------------------- 配役
    def deal(self, rng: random.Random, seats: tuple[Seat, ...]) -> Deal:
        if len(seats) != self.seats:
            raise ValueError(f"座席は {self.seats} 人必要です")
        deck = list(self.deck)
        names = [s.name for s in seats]
        cards: dict[PlayerName, RoleId] = {}
        human_role = self.options.get("human_role")
        if human_role:
            role = parse_role(human_role)
            human = next((s.name for s in seats if s.is_human), None)
            if human is None:
                raise ValueError("人間の座席がないのに役職の希望が指定されています")
            if role not in deck:
                raise ValueError(f"{ROLES[role].name} はこの対局のカードに含まれていません")
            deck.remove(role)
            cards[human] = role
            names.remove(human)
        rng.shuffle(deck)
        cards.update(zip(names, deck))
        center = tuple(deck[len(names):])
        return Deal(cards={s.name: cards[s.name] for s in seats}, center=center)

    def deck_names(self, table: Table) -> list[str]:
        all_cards = [*table.dealt.values(), *table.center_dealt]
        return [ROLES[r].name for r in sorted(all_cards, key=ORDER.get)]

    def brief(self, table: Table, name: PlayerName) -> list[str]:
        lines = super().brief(table, name)
        movers = [ROLES[r].name for r in MOVERS if r in self._roles_in_deck(table)]
        if movers:
            lines.append(
                f"この山札には {'・'.join(movers)} がいます。夜にあなたのカードが別の人や中央と"
                "入れ替わることがあり、本人には分かりません。朝に「誰と誰を入れ替えた」と言う人が"
                "いたら、自分の陣営が変わったかもしれないと考えてください。"
            )
        return lines

    def epilogue(self, table: Table) -> list[str]:
        """夜にカードがどう動いたかを、起きた順に説明する。"""
        lines: list[str] = []
        n = ROLES
        for name in sorted(table.names, key=lambda x: n[table.dealt[x]].night_order or 99):
            role = table.dealt[name]
            fact = table.fact(name, role)
            if fact is None:
                continue
            d = fact.data
            if role == ROBBER and d.get("target", NONE) != NONE:
                lines.append(f"怪盗の {name} は {d['target']} とカードを交換し、「{n[d['now']].name}」になりました。")
            elif role == TROUBLEMAKER and d.get("target", NONE) != NONE:
                lines.append(f"いたずら者の {name} は {d['target']} と {d['target2']} のカードを入れ替えました。")
            elif role == DRUNK:
                lines.append(f"酔っ払いの {name} は自分のカードを {d['target']} と交換しました（新しいカードは「{n[table.cards[name]].name}」）。")
        for name in table.names:
            if table.cards[name] != table.dealt[name]:
                lines.append(
                    f"{name} は「{n[table.dealt[name]].name}」として配られましたが、朝の時点では「{n[table.cards[name]].name}」でした。"
                    + ("" if table.dealt[name] in (ROBBER, INSOMNIAC) else " 本人はそれを知りませんでした。")
                )
        return lines

    def _roles_in_deck(self, table: Table) -> list[RoleId]:
        return sorted(set([*table.dealt.values(), *table.center_dealt]), key=ORDER.get)

    def _role_names(self, table: Table) -> list[str]:
        return [ROLES[r].name for r in self._roles_in_deck(table)]

    # ---------------------------------------------------------------- 説明
    def rules_text(self, table: Table) -> str:
        n, c = len(table.seats), len(table.center_dealt)
        lines = [
            "【ゲームルール（ワンナイト人狼・標準）】",
            f"- {n} 人で遊ぶ。カードは {n + c} 枚。各自 1 枚ずつ持ち、残り {c} 枚は中央に伏せる。だから人狼が場に 1 人もいないこともある。",
            "- 夜に役職が順番に目を覚まして能力を使う。カードが動くことがあり、朝の時点で自分のカードが変わっていても本人は気づけない（怪盗と不眠症者を除く）。",
            "- 昼は自由に話し、最後に全員が同時に 1 人を指差す。最多票の人が処刑される。同数なら全員処刑。誰も 2 票以上を得なければ処刑なし。決選投票はない。",
            "- 勝敗は朝の時点の（最終的な）カードで決まる:",
            "  - 人狼が 1 人でも処刑されれば村人陣営の勝ち",
            "  - 人狼が場にいて、人狼が誰も処刑されなければ人狼陣営の勝ち",
            "  - 人狼が場にいないとき: 誰も処刑されなければ村人陣営の勝ち。誰かが処刑されれば村人陣営の負け",
        ]
        roles = self._roles_in_deck(table)
        if TANNER in roles:
            lines.append("  - 吊人が処刑されれば吊人の単独勝利。人狼陣営は負け。村人陣営は人狼も処刑できていれば勝ち")
        if MINION in roles:
            lines.append("  - 人狼が場におらず下っ端がいるとき: 下っ端以外の誰かが処刑されれば下っ端の勝ち")
        lines.append(f"- 場のカード（{n + c} 枚、公開）: {'、'.join(self.deck_names(table))}")
        lines.append("- 能力:")
        lines.extend(f"  - {ROLES[r].name}: {ROLES[r].ability}" for r in roles)
        lines.append("- 自分自身には投票できない。「処刑なし」という票はない。処刑なしにしたいなら票を散らす。")
        return "\n".join(lines)

    # ---------------------------------------------------------------- 夜
    def night_steps(self, table: Table) -> list[Step]:
        steps: list[Step] = []
        for role in self._roles_in_deck(table):
            spec = ROLES[role]
            if spec.night_order is None:
                continue
            holders = table.holders(role, dealt=True)
            builder = getattr(self, f"_step_{role}")
            steps.append(builder(table, holders))
        steps.sort(key=lambda s: ROLES[s.id].night_order or 0)
        return steps

    def _silent_step(self, role: RoleId, actor: PlayerName | None, title: str) -> Step:
        name = ROLES[role].name
        return Step(
            id=role, actor=actor, title=title, instruction="",
            options=None, apply=lambda t, c: StepResult(announce=[f"{name}は目を閉じてください。"]),
        )

    def _step_werewolf(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "人狼は目を開けて、お互いを確認してください。"
        if not holders:
            return self._silent_step(WEREWOLF, None, title)
        if len(holders) >= 2:
            def apply(t: Table, choice: str | None) -> StepResult:
                facts = []
                for w in holders:
                    mates = "、".join(o for o in holders if o != w)
                    facts.append(t.tell(w, f"仲間の人狼は {mates} だ。", step="werewolf", partners=mates))
                return StepResult(facts=facts, announce=["人狼は目を閉じてください。"])
            return Step(id=WEREWOLF, actor=holders[0], title=title, instruction="", options=None, apply=apply)

        wolf = holders[0]
        options = [center_label(i) for i in range(len(table.center))] + ["見ない"]

        def apply_lone(t: Table, choice: str | None) -> StepResult:
            idx = center_index(choice or "")
            if idx is None or idx >= len(t.center):
                fact = t.tell(wolf, "私は唯一の人狼だった。中央のカードは見なかった。", step="werewolf")
            else:
                seen = ROLES[t.center[idx]].name
                fact = t.tell(wolf, f"私は唯一の人狼だった。{center_label(idx)} のカードは「{seen}」だった。", step="werewolf", target=center_label(idx), seen=seen)
            return StepResult(facts=[fact], announce=["人狼は目を閉じてください。"])

        return Step(
            id=WEREWOLF, actor=wolf,
            title=title + " 人狼が 1 人だけなら、中央のカードを 1 枚見てもよいです。",
            instruction="あなたは唯一の人狼です。中央のカードを 1 枚見ますか。",
            options=options, apply=apply_lone,
            npc_hint="中央にある役職を知れば、その役職を安全に騙れる。見るのが基本。",
        )

    def _step_minion(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "下っ端は目を開けてください。人狼は親指を立てて、下っ端に知らせてください。"
        if not holders:
            return self._silent_step(MINION, None, title)
        minion = holders[0]

        def apply(t: Table, choice: str | None) -> StepResult:
            wolves = t.holders(WEREWOLF, dealt=True)
            text = f"人狼は {'、'.join(wolves)} だ。" if wolves else "人狼は場にいない。中央にある。"
            fact = t.tell(minion, text, step="minion", wolves="、".join(wolves))
            return StepResult(facts=[fact], announce=["下っ端は目を閉じてください。"])

        return Step(id=MINION, actor=minion, title=title, instruction="", options=None, apply=apply)

    def _step_seer(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "占い師は目を開けてください。他の 1 人のカードか、中央のカード 2 枚を見てください。"
        if not holders:
            return self._silent_step(SEER, None, title)
        seer = holders[0]
        labels = [center_label(i) for i in range(len(table.center))]
        options = [*table.others(seer), *(_pair(a, b) for a, b in combinations(labels, 2))]

        def apply(t: Table, choice: str | None) -> StepResult:
            choice = choice if choice in options else options[0]
            if choice in t.names:
                seen = ROLES[t.cards[choice]].name
                fact = t.tell(seer, f"私は {choice} のカードを見た。「{seen}」だった。", step="seer", target=choice, seen=seen)
            else:
                a, b = _split_pair(choice)
                ra = ROLES[t.center[center_index(a)]].name
                rb = ROLES[t.center[center_index(b)]].name
                fact = t.tell(seer, f"私は {a} と {b} を見た。{a} は「{ra}」、{b} は「{rb}」だった。", step="seer", target=a, target2=b, seen=_pair(ra, rb))
            return StepResult(facts=[fact], announce=["占い師は目を閉じてください。"])

        return Step(
            id=SEER, actor=seer, title=title,
            instruction="誰のカードを見ますか。中央を 2 枚見ることもできます。",
            options=options, apply=apply,
            npc_hint="他の 1 人を見れば黒か白がはっきりする。中央を見れば場にいない役職が分かり、その役職を名乗る人が嘘だと分かる。",
        )

    def _step_robber(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "怪盗は目を開けてください。他の 1 人と自分のカードを交換し、新しいカードを見てください。"
        if not holders:
            return self._silent_step(ROBBER, None, title)
        robber = holders[0]
        options = [*table.others(robber), "交換しない"]

        def apply(t: Table, choice: str | None) -> StepResult:
            if choice in t.names:
                t.swap(robber, choice)
                now = t.cards[robber]
                fact = t.tell(robber, f"私は {choice} とカードを交換した。私の新しいカードは「{ROLES[now].name}」だ。", step="robber", target=choice, now=now)
            else:
                fact = t.tell(robber, "私は誰とも交換しなかった。私のカードは怪盗のまま。", step="robber", target=NONE, now=ROBBER)
            return StepResult(facts=[fact], announce=["怪盗は目を閉じてください。"])

        return Step(
            id=ROBBER, actor=robber, title=title,
            instruction="誰とカードを交換しますか。",
            options=options, apply=apply,
            npc_hint="交換すれば相手の元の役職が分かり、自分の陣営はその新しいカードで決まる。交換しなければ怪盗のまま。",
        )

    def _step_troublemaker(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "いたずら者は目を開けてください。他の 2 人のカードを入れ替えてください。"
        if not holders:
            return self._silent_step(TROUBLEMAKER, None, title)
        tm = holders[0]
        options = [_pair(a, b) for a, b in combinations(table.others(tm), 2)] + ["入れ替えない"]

        def apply(t: Table, choice: str | None) -> StepResult:
            pair = _split_pair(choice or "")
            if pair and pair[0] in t.names and pair[1] in t.names:
                t.swap(pair[0], pair[1])
                fact = t.tell(tm, f"私は {pair[0]} と {pair[1]} のカードを入れ替えた。中身は見ていない。", step="troublemaker", target=pair[0], target2=pair[1])
            else:
                fact = t.tell(tm, "私は誰のカードも入れ替えなかった。", step="troublemaker", target=NONE, target2=NONE)
            return StepResult(facts=[fact], announce=["いたずら者は目を閉じてください。"])

        return Step(
            id=TROUBLEMAKER, actor=tm, title=title,
            instruction="どの 2 人のカードを入れ替えますか。",
            options=options, apply=apply,
            npc_hint="入れ替えると 2 人の役職が入れ替わる。朝に 2 人の主張を照らし合わせれば嘘が見える。",
        )

    def _step_drunk(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "酔っ払いは目を開けてください。自分のカードを中央の 1 枚と交換してください。"
        if not holders:
            return self._silent_step(DRUNK, None, title)
        drunk = holders[0]
        options = [center_label(i) for i in range(len(table.center))]

        def apply(t: Table, choice: str | None) -> StepResult:
            idx = center_index(choice or "")
            if idx is None or idx >= len(t.center):
                idx = 0
            t.swap_with_center(drunk, idx)
            fact = t.tell(drunk, f"私は自分のカードを {center_label(idx)} と交換した。新しいカードは見ていない。", step="drunk", target=center_label(idx))
            return StepResult(facts=[fact], announce=["酔っ払いは目を閉じてください。"])

        return Step(id=DRUNK, actor=drunk, title=title, instruction="中央のどのカードと交換しますか。", options=options, apply=apply)

    def _step_insomniac(self, table: Table, holders: list[PlayerName]) -> Step:
        title = "不眠症者は目を開けて、自分のカードを確認してください。"
        if not holders:
            return self._silent_step(INSOMNIAC, None, title)
        who = holders[0]

        def apply(t: Table, choice: str | None) -> StepResult:
            now = t.cards[who]
            fact = t.tell(who, f"目を覚ますと、私のカードは「{ROLES[now].name}」だった。", step="insomniac", now=now)
            return StepResult(facts=[fact], announce=["不眠症者は目を閉じてください。"])

        return Step(id=INSOMNIAC, actor=who, title=title, instruction="", options=None, apply=apply)

    # ---------------------------------------------------------------- 自己認識
    def known_role(self, table: Table, name: PlayerName) -> RoleId:
        dealt = table.dealt[name]
        for step in (ROBBER, INSOMNIAC):
            if dealt == step:
                fact = table.fact(name, step)
                if fact and fact.data.get("now"):
                    return fact.data["now"]
        return dealt

    # ---------------------------------------------------------------- 主張
    def claim_choices(self, table: Table, name: PlayerName) -> dict[str, list[str]]:
        roles = self._role_names(table)
        labels = [center_label(i) for i in range(len(table.center))]
        pairs = [_pair(a, b) for a, b in combinations_with_replacement(roles, 2)]
        return {
            "role": [*roles, SILENT],
            "target": [*table.others(name), *labels, NONE],
            "target2": [*table.others(name), *labels, NONE],
            "seen": [*roles, *pairs, NONE],
        }

    def claim_guide(self, table: Table) -> str:
        return (
            "- 占い師: target に見た相手、seen に見えた役職。中央を 2 枚見たなら target と target2 に中央、seen に「役職Aと役職B」。\n"
            "- 怪盗: target に交換した相手、seen に交換後の自分のカード。交換しなかったなら target は「なし」。\n"
            "- いたずら者: target と target2 に入れ替えた 2 人。\n"
            "- 酔っ払い: target に交換した中央のカード（中央1 など）。\n"
            "- 不眠症者: seen に確認した自分のカード。\n"
            "- 人狼・下っ端・村人・吊人・狩人、または黙秘: target・target2・seen はすべて「なし」。"
        )

    def normalize_claim(self, table: Table, name: PlayerName, claim: Claim) -> Claim:
        role = claim.role
        n = ROLES
        if role == n[SEER].name:
            two = center_index(claim.target) is not None
            return Claim(role, claim.target, claim.target2 if two else NONE, claim.seen)
        if role == n[ROBBER].name:
            return Claim(role, claim.target, NONE, claim.seen if claim.target != NONE else NONE)
        if role == n[TROUBLEMAKER].name:
            return Claim(role, claim.target, claim.target2, NONE)
        if role == n[DRUNK].name:
            return Claim(role, claim.target, NONE, NONE)
        if role == n[INSOMNIAC].name:
            return Claim(role, NONE, NONE, claim.seen)
        return Claim(role)

    def describe_claim(self, claim: Claim) -> str:
        n = ROLES
        r = claim.role
        if claim.silent:
            return "役職を明かしていない"
        if r == n[SEER].name:
            if claim.target2 != NONE:
                return f"占い師と名乗り、{claim.target} と {claim.target2} は「{claim.seen}」だったと報告"
            if claim.target != NONE:
                return f"占い師と名乗り、{claim.target} のカードは「{claim.seen}」だったと報告"
        if r == n[ROBBER].name:
            if claim.target == NONE:
                return "怪盗と名乗り、誰とも交換しなかったと述べる"
            return f"怪盗と名乗り、{claim.target} と交換して今は「{claim.seen}」だと報告"
        if r == n[TROUBLEMAKER].name and claim.target != NONE:
            return f"いたずら者と名乗り、{claim.target} と {claim.target2} を入れ替えたと報告"
        if r == n[DRUNK].name and claim.target != NONE:
            return f"酔っ払いと名乗り、{claim.target} と交換したと報告"
        if r == n[INSOMNIAC].name and claim.seen != NONE:
            return f"不眠症者と名乗り、朝のカードは「{claim.seen}」だったと報告"
        return f"{r}と名乗る"

    def check_claim(self, table: Table, name: PlayerName, claim: Claim) -> list[str]:
        reasons: list[str] = []
        choices = self.claim_choices(table, name)
        n = ROLES
        if claim.role not in choices["role"]:
            return [f"「{claim.role}」はこの対局に存在しない役職です"]

        prior = table.current_claim(name)
        if prior and prior.role not in WEAK_CLAIMS and claim.role != prior.role:
            reasons.append(f"あなたは既に「{prior.role}」を名乗っています。名乗った役職を変えたり取り消したりはできません")
        if prior and prior.role == claim.role and prior.role not in WEAK_CLAIMS and prior != claim:
            reasons.append(f"あなたは既に「{self.describe_claim(prior)}」と述べています。内容を変えないでください")

        others = table.others(name)
        is_center = lambda x: center_index(x) is not None and center_index(x) < len(table.center)
        r = claim.role
        if r == n[SEER].name:
            if claim.target in others:
                if claim.seen not in self._role_names(table):
                    reasons.append("占い師なら seen に見えた役職を 1 つ入れてください")
            elif is_center(claim.target):
                if not is_center(claim.target2) or claim.target2 == claim.target or "と" not in claim.seen:
                    reasons.append("中央を見たなら target と target2 に別々の中央カード、seen に「役職Aと役職B」を入れてください")
            else:
                reasons.append("占い師を名乗るなら、見た相手か中央のカードを述べてください")
        elif r == n[ROBBER].name:
            if claim.target != NONE and (claim.target not in others or claim.seen not in self._role_names(table)):
                reasons.append("怪盗なら target に交換した相手、seen に交換後の自分のカードを入れてください")
        elif r == n[TROUBLEMAKER].name:
            if claim.target != NONE and (claim.target not in others or claim.target2 not in others or claim.target == claim.target2):
                reasons.append("いたずら者なら target と target2 に入れ替えた別々の 2 人を入れてください")
        elif r == n[DRUNK].name:
            if not is_center(claim.target):
                reasons.append("酔っ払いなら target に交換した中央のカードを入れてください")
        elif r == n[INSOMNIAC].name:
            if claim.seen not in self._role_names(table):
                reasons.append("不眠症者なら seen に朝に確認したカードを入れてください")

        # 村人陣営だと信じている人は、行動と見たものを偽らない。
        dealt, known = table.dealt[name], self.known_role(table, name)
        if n[known].team == TEAM_VILLAGE and not claim.silent:
            allowed = {n[dealt].name, n[known].name}
            if r not in allowed:
                reasons.append(
                    f"あなたは自分を「{n[known].name}」だと知っています。村人陣営は偽の役職を名乗りません。"
                    f"名乗るなら {'か'.join(sorted(allowed))}、または黙秘にしてください"
                )
            elif r == n[dealt].name:
                reasons.extend(self._truth_check(table, name, dealt, claim))
        return reasons

    def _truth_check(self, table: Table, name: PlayerName, role: RoleId, claim: Claim) -> list[str]:
        fact = table.fact(name, role)
        if fact is None:
            return []
        d = fact.data
        n = ROLES
        actual: Claim | None = None
        if role == SEER:
            actual = Claim(n[SEER].name, d.get("target", NONE), d.get("target2", NONE), d.get("seen", NONE))
        elif role == ROBBER:
            now = d.get("now")
            actual = Claim(n[ROBBER].name, d.get("target", NONE), NONE, n[now].name if now and d.get("target") != NONE else NONE)
        elif role == TROUBLEMAKER:
            actual = Claim(n[TROUBLEMAKER].name, d.get("target", NONE), d.get("target2", NONE))
            if {claim.target, claim.target2} == {actual.target, actual.target2}:
                return []
        elif role == DRUNK:
            actual = Claim(n[DRUNK].name, d.get("target", NONE))
        elif role == INSOMNIAC:
            actual = Claim(n[INSOMNIAC].name, seen=n[d["now"]].name)
        if actual is not None and actual != claim:
            return [f"あなたが実際に行った・見たことは「{self.describe_claim(actual)}」です。これと違う報告はできません"]
        return []

    # ---------------------------------------------------------------- 投票
    def vote_options(self, table: Table, name: PlayerName, restrict: tuple[PlayerName, ...] = ()) -> list[str]:
        return table.others(name)

    def resolve(self, table: Table, ballots: dict[PlayerName, str], *, runoff: bool = False) -> Resolution:
        counts = Counter(ballots.values())
        tally = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
        if not counts or max(counts.values()) <= 1:
            return Resolution(tally, (), ["誰も 2 票以上を得ませんでした。処刑はありません。"])
        top = max(counts.values())
        eliminated = sorted(k for k, v in counts.items() if v == top)
        if len(eliminated) == 1:
            lines = [f"{eliminated[0]} が最多の {top} 票で処刑されます。"]
        else:
            lines = [f"{'、'.join(eliminated)} が {top} 票で並びました。同数のため全員処刑されます。"]
        for victim in list(eliminated):
            if table.cards[victim] == HUNTER:
                target = ballots.get(victim)
                if target and target not in eliminated:
                    eliminated.append(target)
                    lines.append(f"{victim} は狩人でした。指差していた {target} も処刑されます。")
        return Resolution(tally, tuple(eliminated), lines)

    def outcome(self, table: Table, resolution: Resolution) -> Outcome:
        dead = set(resolution.eliminated)
        cards = table.cards
        team = lambda t: tuple(n for n in table.names if self.team_of(table, n) == t)
        wolves = table.holders(WEREWOLF)
        wolf_dead = [n for n in dead if cards[n] == WEREWOLF]
        tanner_dead = [n for n in dead if cards[n] == TANNER]
        minions = table.holders(MINION)

        if tanner_dead:
            winners = list(tanner_dead)
            detail = f"{'、'.join(tanner_dead)}（吊人）が処刑されたため、吊人の勝利。"
            if wolf_dead:
                winners += list(team(TEAM_VILLAGE))
                detail += " 人狼も処刑されたので村人陣営も勝利。"
            else:
                detail += " 人狼陣営は敗北。"
            return Outcome("吊人の勝利", detail, tuple(winners))
        if wolf_dead:
            return Outcome("村人陣営の勝利", f"{'、'.join(wolf_dead)}（人狼）を処刑した。", team(TEAM_VILLAGE))
        if wolves:
            detail = "人狼を処刑できなかった。" if not dead else f"人狼ではない {'、'.join(sorted(dead))} を処刑してしまった。"
            return Outcome("人狼陣営の勝利", detail, team(TEAM_WOLF))
        # 人狼は中央にある。
        if not dead:
            return Outcome("村人陣営の勝利", "人狼は場にいなかった。誰も処刑せずに終えた。", team(TEAM_VILLAGE))
        minion_dead = [n for n in dead if cards[n] == MINION]
        if minions and not minion_dead:
            return Outcome("下っ端の勝利", f"人狼は場にいなかったが、{'、'.join(sorted(dead))} が処刑されたため下っ端の勝利。", tuple(minions))
        if minion_dead:
            return Outcome("村人陣営の勝利", f"人狼は場にいなかった。下っ端 {'、'.join(minion_dead)} を処刑した。", team(TEAM_VILLAGE))
        return Outcome("全員敗北", f"人狼は場にいなかったのに {'、'.join(sorted(dead))} を処刑してしまった。", ())

    # ---------------------------------------------------------------- 助言
    def strategy_hint(self, table: Table, name: PlayerName) -> str:
        known = self.known_role(table, name)
        parts = [_HINTS.get(table.dealt[name], "")]
        if known != table.dealt[name]:
            parts.append(f"（注意: あなたのカードはいま「{ROLES[known].name}」です。勝敗はこちらで決まります。）\n" + _HINTS.get(known, ""))
        return "\n".join(p for p in parts if p)

    def stakes(self, table: Table, name: PlayerName) -> str:
        known = self.known_role(table, name)
        team = ROLES[known].team
        if known == TANNER:
            return "あなたは自分が処刑されたときだけ勝ちます。"
        if known == MINION:
            return "人狼が処刑されなければ勝ちです。自分が処刑されても構いません。人狼と思う相手には投票しないでください。"
        if team == TEAM_WOLF:
            return "あなたはいま人狼です。あなたに票が集まると負けです。別の誰かに票を集めてください。"
        return (
            "人狼を処刑できれば勝ちです。人狼が場にいないと思うなら、誰も 2 票以上にならないよう票を散らすのが正解です。"
        )
