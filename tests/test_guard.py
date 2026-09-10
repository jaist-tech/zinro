"""発言テキスト検査のテスト。

旧 ``run.py`` の ``sanitize_sentence`` で実測した壊れ方を、そのまま
リグレッションケースとして固定する。
"""

import pytest

from zinro.guard import (
    clamp,
    find_secret_leak,
    fix_self_reference,
    has_kana,
    inspect,
    normalize,
    polish,
    strip_terminal_noise,
)


# ---------------------------------------------------------------- 端末制御コード
def test_ansi_escapes_are_removed():
    """``ollama run`` は 80 桁で折り返し、カーソル制御を stdout に書き込む。

    旧 ``sanitize_sentence`` は ``\\x1b`` を一切扱わず、発言とログに素通りしていた。
    """
    dirty = "Bさんは人狼だ\x1b[K\n。確信を持って報告する。"
    assert "\x1b" not in strip_terminal_noise(dirty)
    assert polish(dirty, "X", max_chars=260) == "Bさんは人狼だ。確信を持って報告する。"


def test_cursor_back_sequences_are_removed():
    dirty = "投票先はAさんです\x1b[5D\x1b[K\nす。"
    assert "\x1b" not in polish(dirty, "B", max_chars=260)


def test_control_characters_are_removed():
    assert "\x00" not in strip_terminal_noise("あ\x00い\x07う")


# ---------------------------------------------------------------- 破壊しないこと
def test_a_sentence_with_a_colon_survives():
    """旧実装: '私の推理：Bさんが人狼です。' -> '' （全消滅）。

    「漢字…コロン…。」を丸ごと削る正規表現が原因だった。
    """
    out = polish("私の推理：Bさんが人狼です。", "X", max_chars=260)
    assert "Bさん" in out and "人狼" in out


def test_japanese_words_on_the_old_chinese_blacklist_survive():
    """旧実装は ``需要|可以|方式`` などを無条件に削っていた。

    ``需要`` も ``方式`` も日本語として通用するため、文が崩れていた。
    """
    out = polish("需要と供給の方式を考えます。", "X", max_chars=260)
    assert "需要" in out and "方式" in out


def test_bracketed_text_survives():
    """旧実装は ``r'\\[.*?\\]'`` で角括弧の中身をすべて削っていた。"""
    out = polish("結論[重要]はAさんが人狼です。", "X", max_chars=260)
    assert "重要" in out


# ---------------------------------------------------------------- 整形
def test_markup_is_stripped_but_content_kept():
    out = polish("**私は占い師です**。<b>Aさん</b>が人狼でした。", "X", max_chars=260)
    assert out.startswith("私は占い師です")
    assert "<" not in out and "*" not in out


def test_clamp_keeps_the_last_sentence_not_the_first():
    """旧実装は最初の文末記号で切っていたため 327 文字が 13 文字になった。"""
    text = "これは一文目です。" * 30
    out = clamp(text, 260)
    assert 200 < len(out) <= 260
    assert out.endswith("。")


def test_clamp_appends_a_period_when_missing():
    assert clamp("私は占い師です", 260).endswith("。")


def test_clamp_leaves_short_text_alone():
    assert clamp("私は占い師です。", 260) == "私は占い師です。"


def test_newlines_collapse_without_stranding_punctuation():
    assert normalize("人狼だ\n。次は") == "人狼だ。次は"


# ---------------------------------------------------------------- 言語チェック
def test_kana_detection_catches_english_and_chinese_output():
    assert has_kana("私は占い師です。")
    assert not has_kana("I am the seer, please vote for A.")
    assert not has_kana("我是占卜师，请投票给A。")


def test_english_output_is_rejected_rather_than_mangled():
    assert inspect("I am the seer. Vote for A.") is not None


# ---------------------------------------------------------------- 漏洩検出
@pytest.mark.parametrize(
    "marker",
    ["【戦略】", "【あなたの役職】", "あなたの役職", "ctx:secret", "Thinking...", "<say>"],
)
def test_prompt_scaffolding_is_flagged(marker):
    assert inspect(f"私は占い師です。{marker} Aさんが人狼です。") is not None


def test_verbatim_secret_is_flagged():
    secret = "あなたは吊人です。あなた自身が処刑されれば、あなたの単独勝利です。"
    text = "私の考えでは、あなた自身が処刑されれば、あなたの単独勝利ですから。"
    assert find_secret_leak(text, [secret]) is not None
    assert inspect(text, secrets=[secret]) is not None


def test_a_legitimate_paraphrase_is_not_flagged():
    """吊人が自ら『処刑されたい』と言うのは正当な戦術なので通す。"""
    secret = "あなたは吊人です。あなた自身が処刑されれば、あなたの単独勝利です。"
    text = "私は吊人です。私を処刑してください。"
    assert inspect(text, secrets=[secret]) is None


def test_a_clean_seer_report_passes():
    secret = "あなたは占い師です。夜に 1 人を占い、その人が人狼かどうかを知っています。"
    text = "私は占い師です。Aさんを占って人狼でした。Aさんに投票してください。"
    assert inspect(text, secrets=[secret], min_chars=10) is None


def test_empty_and_short_output_is_rejected():
    assert inspect("") is not None
    assert inspect("   ") is not None
    assert inspect("はい。", min_chars=20) is not None


def test_the_ellipsis_only_utterance_is_rejected():
    """旧実装が実際に生成した発言。``<say>…</say>`` の復唱を拾った結果。"""
    assert inspect("…。", min_chars=10) is not None


# ---------------------------------------------------------------- 自己言及
def test_honorific_self_reference_becomes_first_person():
    assert fix_self_reference("Aさんは村人です。", "A") == "私は村人です。"


def test_bare_self_reference_in_an_enumeration_is_fixed():
    out = fix_self_reference("A、C、Dの全員が支持しています。", "D")
    assert out == "A、C、私の全員が支持しています。"


def test_other_players_are_left_alone():
    assert fix_self_reference("Dさんの発言は矛盾している。", "B") == (
        "Dさんの発言は矛盾している。"
    )


def test_unrelated_words_starting_with_the_letter_are_untouched():
    assert fix_self_reference("DAYの話ではない。", "D") == "DAYの話ではない。"


def test_answers_get_the_same_treatment_as_speeches():
    """旧実装は質問フェーズの回答に清洗を一切かけていなかった。"""
    dirty = "\x1b[KAさんの質問に答えます。**戦略**: 私は村人です。"
    out = polish(dirty, "A", max_chars=260)
    assert "\x1b" not in out and "**" not in out
    assert out.startswith("私の質問に答えます")


# ---------------------------------------------------------------- 思考ブロック
def test_inline_think_blocks_are_dropped_with_their_contents():
    """タグだけ消すと思考の中身が発言として残ってしまう。"""
    raw = "<think>I am the seer. A is the wolf. Let me claim it.</think>私は占い師です。Aさんが人狼でした。"
    out = polish(raw, "B", max_chars=260)
    assert out.startswith("私は占い師です")
    assert "seer" not in out and "wolf" not in out


def test_an_unclosed_think_block_discards_the_rest():
    raw = "私は占い師です。Aさんが人狼でした。<think>now what should I do"
    out = polish(raw, "B", max_chars=260)
    assert "now what" not in out
    assert "私は占い師です" in out


def test_a_reasoning_tag_variant_is_handled():
    raw = "<reasoning>internal</reasoning>私は村人です。Aさんを疑っています。"
    assert "internal" not in polish(raw, "B", max_chars=260)


# ---------------------------------------------------------------- 退化した発言
def test_an_ascii_ellipsis_utterance_is_rejected():
    """旧実装が実際に出した発言は ASCII のピリオド 3 つだった。

    全角の ``…`` だけを想定した検出では取りこぼす。
    """
    assert inspect("...", min_chars=20) is not None
    assert inspect("。", min_chars=20) is not None
    assert inspect("・・・", min_chars=20) is not None
