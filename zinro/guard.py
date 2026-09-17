"""発言テキストの検査と整形。

旧 ``sanitize_sentence`` は 20 以上の正規表現で「怪しい部分を削る」方式だった。
その結果、正当な日本語まで破壊していた:

    '私の推理：Bさんが人狼です。' -> ''
    '需要な情報が可以ありません。' -> 'な情報がありません。'

一方で ``\\x1b`` を一切扱わないため、``ollama run`` が stdout に流し込む
端末制御コードは素通りしていた。また質問フェーズの回答は
``if tag == "say":`` の外にあり、清洗を完全に迂回していた。

方針を反転させる。**削るのではなく検出して却下し、再生成させる。**
確実にゴミである要素（端末制御コード・マークアップ）だけを機械的に除去し、
情報漏洩や言語間違いは ``inspect`` が理由付きで報告する。
"""

from __future__ import annotations

import re
import unicodedata

from .core.table import PlayerName as PlayerId

# ---------------------------------------------------------------- 確実なゴミの除去
#: CSI / OSC / 単独エスケープなど、端末制御シーケンス全般。
_ANSI = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b[@-Z\\-_]"  # 2 文字エスケープ
)
#: 改行・タブを除く C0/C1 制御文字。
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

#: 思考ブロック。``think=False`` なら出ないが、モデルによっては本文に
#: ``<think>`` を混ぜてくる。タグだけ消すと思考の中身が発言として残るので、
#: ブロックごと落とす。閉じタグが無い場合は以降すべてを捨てる。
_THINK_BLOCK = re.compile(
    r"<(?P<tag>think|thinking|reasoning)>.*?</(?P=tag)>"
    r"|<(?:think|thinking|reasoning)>.*",
    re.S | re.I,
)
_HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")
_CODE_FENCE = re.compile(r"```.*?```", re.S)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_BOLD = re.compile(r"\*{1,3}([^*]+)\*{1,3}")
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+", re.M)
_BLOCKQUOTE = re.compile(r"^\s*>+\s*", re.M)
_HRULE = re.compile(r"^\s*(?:-{3,}|={3,}|_{3,})\s*$", re.M)
_WS = re.compile(r"[ \t　]+")

#: 日本語の約物の前後に入り込んだ空白。折り返し由来のものを畳む。
_SPACE_BEFORE_PUNCT = re.compile("[ \u3000]+([。、．，！？」』）)])")
_SPACE_AFTER_OPEN = re.compile("([「『（(])[ \u3000]+")

_SENTENCE_END = "。．.!！?？"


def strip_terminal_noise(text: str) -> str:
    """ANSI エスケープと制御文字を除去する。

    ``ollama run`` は 80 桁で折り返しつつ ``\\x1b[5D\\x1b[K`` のような
    カーソル制御を stdout に書き込むため、日本語の文中に混入する。
    HTTP API に移行すれば本来出ないが、二重の保険として残す。
    """
    text = _ANSI.sub("", text)
    return _CONTROL.sub("", text)


def strip_markup(text: str) -> str:
    """HTML タグと Markdown 記法を落として素の本文にする。"""
    text = _THINK_BLOCK.sub(" ", text)
    text = _CODE_FENCE.sub(" ", text)
    text = _HTML_TAG.sub("", text)
    text = _INLINE_CODE.sub(r"\1", text)
    text = _HRULE.sub(" ", text)
    text = _HEADING.sub("", text)
    text = _BLOCKQUOTE.sub("", text)
    text = _BULLET.sub("", text)
    text = _BOLD.sub(r"\1", text)
    return text


def normalize(text: str) -> str:
    """1 行の発言として読める形に整える。"""
    text = strip_terminal_noise(text)
    text = strip_markup(text)
    text = text.replace("\r", "\n")
    text = re.sub(r"\n+", " ", text)
    text = _WS.sub(" ", text)
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN.sub(r"\1", text)
    return text.strip().strip("「」\"'")


def clamp(text: str, max_chars: int) -> str:
    """上限を超える場合、**最後**の文末記号で切る。

    旧実装は ``re.search`` で最初の文末記号を探していたため、
    327 文字の発言が 13 文字（第 1 文のみ）に縮んでいた。
    """
    if not text:
        return text
    if len(text) > max_chars:
        window = text[:max_chars]
        cut = max((window.rfind(ch) for ch in _SENTENCE_END), default=-1)
        text = window[: cut + 1] if cut > 0 else window
    if text and text[-1] not in _SENTENCE_END:
        text += "。"
    return text


# ---------------------------------------------------------------- 検査
#: プロンプトの構造そのものが出力に現れたら漏洩とみなす。
SCAFFOLD_MARKERS: tuple[str, ...] = (
    "【戦略】",
    "【あなたの役職】",
    "【これまでの会話】",
    "【ルール】",
    "【現在の状況】",
    "あなたの役職",
    "ctx:secret",
    "Thinking...",
    "done thinking",
    "system:",
    "<say>",
    "</say>",
    "§END",
)

_KANA = re.compile(r"[぀-ゟ゠-ヿ]")


def has_kana(text: str) -> bool:
    """ひらがな・カタカナを含むか。

    中国語や英語で出力してしまった場合、仮名は現れない。旧実装のような
    中国語キーワード黒名单（``需要|可以|方式`` — いずれも日本語でも使う）で
    部分削除するより、言語ごと却下して再生成させるほうが安全。
    """
    return bool(_KANA.search(text))


def _windows(text: str, size: int) -> set[str]:
    squeezed = _WS.sub("", text)
    if len(squeezed) <= size:
        return {squeezed} if squeezed else set()
    return {squeezed[i : i + size] for i in range(len(squeezed) - size + 1)}


def find_secret_leak(text: str, secrets: list[str], window: int = 14) -> str | None:
    """秘密情報の逐語的な引き写しを検出する。

    完全一致ではなく ``window`` 文字の重なりで判定する。モデルは
    秘密文をそのまま貼り付ける傾向があり、部分一致でも十分に致命的。
    """
    haystack = _WS.sub("", text)
    if not haystack:
        return None
    for secret in secrets:
        for chunk in _windows(secret, window):
            if chunk and chunk in haystack:
                return chunk
    return None


def inspect(
    text: str,
    *,
    secrets: list[str] | None = None,
    min_chars: int = 1,
    language: str = "ja",
) -> str | None:
    """発言として許容できない理由を返す。問題なければ None。

    削除ではなく却下なので、呼び出し側は理由をモデルに返して再生成できる。
    """
    if not text or not text.strip():
        return "発言が空です"
    if len(text) < min_chars:
        return f"発言が短すぎます（{len(text)} 文字 / 最低 {min_chars} 文字）"
    if language == "ja" and not has_kana(text):
        return "日本語（ひらがな・カタカナ）が含まれていません"
    if language == "zh" and not re.search(r"[\u4e00-\u9fff]", text):
        return "请使用简体中文发言"
    if language == "zh" and (has_kana(text) or re.search(r"[\uac00-\ud7af]", text)):
        return "请把整段发言改写为简体中文，不要夹杂日语假名或韩语。自称用‘我’。"
    if language == "en" and not re.search(r"[A-Za-z]{2,}", text):
        return "Please speak in English"
    if language == "en" and re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", text):
        return "Rewrite your entire speech in English, including all role names. Do not mix languages."
    for marker in SCAFFOLD_MARKERS:
        if marker in text:
            return f"プロンプトの内容が漏れています: {marker!r}"
    leak = find_secret_leak(text, secrets or [])
    if leak:
        return f"秘密情報が漏れています: {leak!r}"
    return None


# ---------------------------------------------------------------- 自己言及の修正
def fix_self_reference(text: str, speaker: PlayerId) -> str:
    """発言者が自分を三人称で呼んでいる箇所を一人称に直す。

    旧実装と違い、質問フェーズの回答にも適用する。
    """
    if not text or not speaker:
        return text
    name = re.escape(speaker)
    text = re.sub(rf"{name}\s*さん", "私", text)
    text = re.sub(rf"私\s*[（(]\s*{name}\s*[)）]", "私", text)
    # 「A、C、Dの全員」のように敬称なしで自分を列挙する形も直す。
    # 助詞・約物が続くときだけ置換し、他の語の一部を壊さないようにする。
    text = re.sub(rf"(?<![A-Za-z]){name}(?=[のはがをにでとも、。！？])", "私", text)
    text = re.sub(r"私\s*[（(]\s*私\s*[)）]", "私", text)
    text = re.sub(r"私と私", "私", text)
    return text


def polish(
    raw: str,
    speaker: PlayerId,
    *,
    max_chars: int,
) -> str:
    """モデル出力を発言テキストに整形する（検査は ``inspect`` が別途行う）。"""
    text = unicodedata.normalize("NFKC", normalize(raw))
    # 全角英字を先に畳んでおかないと「Ａさん」が自己言及として検出できない。
    text = fix_self_reference(text, speaker)
    return clamp(text, max_chars)
