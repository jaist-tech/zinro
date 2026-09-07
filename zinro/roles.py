"""役職とその陣営・能力の定義。

役職名は日本語を正典とし、英語名は CLI 引数と旧 run.py の設定キー
（``DISCLOSE_TO_USER`` など）との後方互換のために保持する。
"""

from __future__ import annotations

from enum import Enum


class Camp(Enum):
    """勝敗判定の単位となる陣営。"""

    CITIZEN = "市民陣営"
    WEREWOLF = "人狼陣営"
    THIRD = "第三陣営"


class Role(Enum):
    """7 役職 + 村長（USER 相当の 5 人目の席）。

    値は日本語名。``combos_4`` のディレクトリ名・ファイル名がこの表記なので、
    語彙をここに一元化しておく。
    """

    WEREWOLF = "人狼"
    MADMAN = "狂人"
    SEER = "占い"
    HANGED_MAN = "吊人"
    DICTATOR = "独裁"
    HUNTER = "狩人"
    VILLAGER = "村人"
    MAYOR = "村長"

    @property
    def jp(self) -> str:
        return self.value

    @property
    def en(self) -> str:
        return _EN[self]

    @property
    def camp(self) -> Camp:
        return _CAMP[self]

    @property
    def spoken(self) -> str:
        """会話で名乗るときの自然な言い方（「占い」ではなく「占い師」）。"""
        return _SPOKEN.get(self, self.value)

    @property
    def seen_as(self) -> str:
        """占い結果としての見え方。人狼だけが黒、狂人も含め他は白。"""
        return Role.WEREWOLF.jp if self is Role.WEREWOLF else Role.VILLAGER.jp

    @classmethod
    def parse(cls, name: str) -> Role:
        """日本語名・英語名のどちらでも受け付ける。"""
        key = name.strip()
        for role in cls:
            if key == role.value or key.lower() == role.en.lower():
                return role
        raise ValueError(f"未知の役職名: {name!r}")


#: ファイル名・列挙値は簡潔さ優先だが、台詞では自然な呼称を使う。
_SPOKEN: dict[Role, str] = {
    Role.SEER: "占い師",
    Role.DICTATOR: "独裁者",
}

_EN: dict[Role, str] = {
    Role.WEREWOLF: "Werewolf",
    Role.MADMAN: "Madman",
    Role.SEER: "Seer",
    Role.HANGED_MAN: "Hanged_Man",
    Role.DICTATOR: "Dictator",
    Role.HUNTER: "Hunter",
    Role.VILLAGER: "Villager",
    Role.MAYOR: "Mayor",
}

# 独裁者は rule.md の「役職一覧」で「強力な市民」と定義されている。
# 処刑をリダイレクトする能力を持つが、陣営としては市民として数える。
_CAMP: dict[Role, Camp] = {
    Role.WEREWOLF: Camp.WEREWOLF,
    Role.MADMAN: Camp.WEREWOLF,
    Role.SEER: Camp.CITIZEN,
    Role.HANGED_MAN: Camp.THIRD,
    Role.DICTATOR: Camp.CITIZEN,
    Role.HUNTER: Camp.CITIZEN,
    Role.VILLAGER: Camp.CITIZEN,
    Role.MAYOR: Camp.CITIZEN,
}

#: ランダム選択の候補となる 7 役職（村長は 5 人目の席として常に別枠）。
CANDIDATE_ROLES: tuple[Role, ...] = (
    Role.WEREWOLF,
    Role.MADMAN,
    Role.SEER,
    Role.HANGED_MAN,
    Role.DICTATOR,
    Role.HUNTER,
    Role.VILLAGER,
)

#: 人狼陣営を成立させうる役職。1 局に必ず 1 つ以上入るよう保証する。
WOLFISH_ROLES: frozenset[Role] = frozenset({Role.WEREWOLF, Role.MADMAN})

#: 各役職が自分について知っている前提知識（夜の情報より前の、静的な自己認識）。
SELF_KNOWLEDGE: dict[Role, str] = {
    Role.WEREWOLF: "あなたは人狼です。人狼以外の誰かが処刑されれば人狼陣営の勝ちです。正体は絶対に隠してください。",
    Role.MADMAN: "あなたは狂人（人狼陣営）です。占われても白と出ます。誰が人狼かは知りません。場を撹乱し、人狼以外を処刑させてください。",
    Role.SEER: "あなたは占い師です。夜に 1 人を占い、その人が人狼かどうかを知っています。",
    Role.HUNTER: "あなたは狩人です。誰も処刑されなかった場合にかぎり、あなたが 1 人を指名して処刑できます。",
    Role.DICTATOR: "あなたは独裁者です。あなたが処刑された場合、投票は無効になり、あなたの投票先が代わりに処刑されます。",
    Role.HANGED_MAN: "あなたは吊人です。あなた自身が処刑されれば、あなたの単独勝利です。他の全員が敗北します。",
    Role.VILLAGER: "あなたは村人です。特殊能力はありません。議論から人狼を推理して処刑に導いてください。",
    Role.MAYOR: "あなたは村長です。特殊能力はなく、占われても白と出ます。市民陣営として人狼の処刑を目指してください。",
}
