# LLM 駆動ワンナイト人狼

ローカル LLM（Ollama）を NPC として動かすワンナイト人狼。LLM 4 人 + 人間 1 人で
議論・推理・投票を行う。**ルールと決定は Python が担い、LLM は言葉づかいだけを担う**
二段構成になっている。

## 特徴

- **5 人プレイ**: LLM 4 人 + 人間 1 人（`--auto` で全員 LLM）
- **7 役職から 4 つを抽選** + 村長。誰が村長を引くかも抽選なので、**人間も本物の役職を引く**
- **二段構成の NPC**: JSON Schema で決定を取り、それを台詞に言い換える。
  日本語の出来が勝敗に影響しない
- **35 組み合わせの戦略コーパス**（`combos_4/`）を話術のヒントとして利用
- **質問フェーズ**: NPC に個別質問できる
- **Web UI**: Gradio（プロセス内。subprocess を挟まない）
- **完全ローカル**: 外部 API を使わない

## 必要要件

- Python 3.10 以上
- [Ollama](https://ollama.ai/)（`ollama serve` が動作していること）
- 日本語の生成品質が実用になるモデル 1 つ

```bash
pip install -r requirements.txt

# モデルの例（どれか 1 つでよい）
ollama pull qwen3:32b
ollama pull qwen2.5:72b
```

## 使い方

### CLI

```bash
# 対話プレイ
python run.py --model qwen3:32b

# 全員 LLM の自動対局（観戦・評測用）
python run.py --auto --model qwen3:32b

# 再現可能な対局
python run.py --auto --seed 42

# 役職を固定
python run.py --roles 人狼,占い,狩人,村人

# 難易度を下げる（人狼が誰かを開示）
python run.py --disclose 人狼

# プロンプトと決定を表示
python run.py --debug
```

| オプション | 説明 |
|-----------|------|
| `--model <名前>` | 使用する Ollama モデル |
| `--host <URL>` | Ollama の URL（既定 `http://localhost:11434`） |
| `--roles <役職,...>` | 4 役職を固定（重複はエラー） |
| `--rounds <n>` | 発言の周回数（既定 2） |
| `--seed <n>` | 乱数シード。同じ値なら同じ対局になる |
| `--auto` | 全員 LLM |
| `--debug` | プロンプト・決定・却下理由を表示 |
| `--think` | 思考モデルの思考出力を有効化（大幅に遅くなる） |
| `--allow-wolfless` | 人狼不在の組み合わせも許可 |
| `--disclose <役職,...>` | 指定役職の持ち主を人間に開示 |

### Web UI

```bash
python -m web.app
# http://localhost:7860
```

環境変数: `ZINRO_PORT`, `ZINRO_HOST`, `ZINRO_SHARE=1`（公開トンネル。既定は無効）。

## アーキテクチャ

```
                 ┌──────────────┐
   combos_4/ ───▶│  strategy.py │──┐         話術のヒント
                 └──────────────┘  │
                 ┌──────────────┐  ▼
   rule.md  ───▶ │  prompts.py  │─────┐
                 └──────────────┘     │
                                      ▼
   ① 決定   agent.decide ──▶ llm.chat_json(format=schema)
                    │                 │
                    ▼                 │  JSON
            decision.parse_decision ◀─┘   ルール適合性を検証
                    │                     違反なら理由付きで再生成
                    ▼                     最後は決定論的な合法手
              Decision（確定）
                    │
   ② 台詞   agent.speak_iter ──▶ llm.chat_stream
                    │                 │
                    ▼                 │  日本語
              guard.inspect ◀─────────┘   漏洩・言語違いを検出して再生成
                    │
                    ▼
             engine.run() ──▶ Event 列 ──▶ cli.py / web/app.py
                    │
                    ▼
               rules.py（純関数：集計・特殊能力・勝敗判定）
```

**なぜ二段にするか**: LLM に「日本語の発言」を作らせてそこから投票先を読み取ると、
発言の品質が勝敗に直結してしまう。決定を先に構造化して確定させておけば、
台詞が多少崩れても対局は成立する。

## テスト

```bash
python -m pytest          # 128 件。LLM も GPU も不要
```

`tests/` はルール表の全網羅に加えて、旧実装で実測した不具合を
リグレッションケースとして固定している。

## 精度の評測

```bash
python tools/eval.py --games 10 --model qwen3:32b --out eval_new.json
```

非法投票率・情報漏洩率・空発言率・占い師の虚偽報告率・陣営勝率・
レイテンシを JSON で出力する。旧実装のテキストログも
`--score-legacy log/game/.../game_*.txt` で同じ検出器にかけられる。

## ディレクトリ構造

```
zinro/
├── run.py                 # 後方互換のエントリポイント（zinro.cli を呼ぶだけ）
├── archive_run_v1.py      # 旧版（1111 行のモノリス）。比較用に保存
├── rule.md                # ルールの正典。rules.py と一対一で対応
├── prompt.md              # 戦略コーパスを生成したときの指示書
├── create_role.sh         # 組み合わせディレクトリの雛形生成
├── zinro/
│   ├── config.py          # Settings（旧版のグローバル変数群の置き換え）
│   ├── roles.py           # 役職・陣営・占い結果の見え方
│   ├── state.py           # GameState / Commitment（CO と占い報告の記録）
│   ├── rules.py           # 純関数のルールエンジン
│   ├── llm.py             # Ollama HTTP クライアント（JSON Schema・並列・seed）
│   ├── decision.py        # 決定スキーマと検証、決定論的な代替手
│   ├── prompts.py         # system / user プロンプト構築
│   ├── agent.py           # 二段構成の NPC
│   ├── guard.py           # 発言の検査と整形
│   ├── strategy.py        # combos_4 の索引とガイド整形
│   ├── engine.py          # 進行（Event を yield するジェネレータ）
│   ├── session.py         # UI 向けのセッション（Gradio 非依存）
│   ├── events.py          # イベント定義
│   ├── logbook.py         # テキスト + JSON ログ
│   └── cli.py             # CLI
├── web/app.py             # Gradio UI
├── tools/eval.py          # 精度評測
├── tests/                 # 128 件
├── combos_4/              # 35 組み合わせ × 4 役職の戦略ガイド
├── _base_guides/          # 役職別の共通ガイド（村長を含む）
└── log/                   # 対局ログ（.txt と .json）
```

## 戦略コーパスの編集

`combos_4/<役職組み合わせ>/<役職名>.md` を編集すると NPC の話術が変わる。
二段構成では**コーパスは決定の唯一の根拠ではなく、状況判断と口調のヒント**として
扱われる。``` で囲んだ発言例は台詞生成の口調参考として使われる。

役職ファイルが無い組み合わせは `_base_guides/<役職名>.md` に自動でフォールバックする。

新しい組み合わせのひな型を作る場合:

```bash
bash create_role.sh
```

## 旧版（v1）からの主な修正

実測で確認した不具合と、その対処。

| # | 症状 | 原因 | 対処 |
|---|------|------|------|
| 1 | 発言に `\x1b[K` などが混入 | `ollama run` CLI が 80 桁で折り返し、カーソル制御を stdout に書く | HTTP API に移行（同一プロンプトで 74 秒 → 25 秒） |
| 2 | 占い師の発言が「...」になる | `extract_tagged` が**最初**の `<say>` を拾い、モデルが思考中に復唱した書式にマッチ | 決定を JSON Schema で取得。台詞は言い換えのみ |
| 3 | 投票が実質ランダム | `parse_vote` の fallback が `\b(A\|B\|C\|D)\b`。Python の `\w` は Unicode 対応なので「Bさん」にマッチしない | 投票は検証済み enum から決まる |
| 4 | 正当な日本語が消える | 「漢字…コロン…。」を削る正規表現、`需要\|可以\|方式` の黒名单、`\[.*?\]` の一括削除 | 削除ではなく検出して再生成 |
| 5 | 質問フェーズで秘密情報が漏れる | 清洗が `if tag == "say":` の内側にあり `answer` は無検査 | 全出力経路に同じ検査を適用 |
| 6 | 市民陣営がほぼ自動的に勝つ | 35 組み合わせ中 15 個に人狼がいない | 抽選で人狼を必ず含める |
| 7 | 平票が人狼陣営の勝ちに直行 | 同票 = 処刑なし = 人狼勝利 | 同票者だけで決選投票を 1 回 |
| 8 | 狩人の発動条件が 3 か所で不一致 | `rule.md` と `README`/実装が別 | 「誰も処刑されなかった場合」に一本化 |
| 9 | 独裁者の SKIP が「同票」と表示 | 理由を持たずに分岐していた | 処刑なしの理由を列挙型に |
| 10 | 人間が毎回村長で固定 | `roles[USER] = "Mayor"` がハードコード | 村長の席も抽選 |
| 11 | `--auto` の村長 NPC が戦略ゼロ | `村長.md` が 35 組み合わせ中 1 つにしか無い | 共通ガイド + フォールバック |
| 12 | NPC がルールを知らない | `RAG_INCLUDE_RULES = False` かつプロンプトにルール記述なし | 対局に関係するルールだけを system に入れる |
| 13 | 文脈が溢れると戦略が消える | `ctx[-N:]` で先頭から切っていた | 会話ログを古い方から切る |
| 14 | 発言が最長 1928 字 / 逆に 1 文に縮む | 総量上限なし、切断位置が**最初**の句点 | 総量上限 + 最後の句点で切断 |
| 15 | 空応答時の埋め草が禁止表現 | fallback が `"様子を見ています。"` | 決定から台詞を組み立てる |
| 16 | Web UI が永久に空白 | `python3 run.py`（`-u` なし）の stdout がパイプでブロックバッファ。16 分間ログ 0 バイトを実測 | プロセス内 Gradio。入力待ちは `Prompt` イベントで明示 |
| 17 | 組み合わせの索引が毎回全走査 | `'_'.join(sorted(...))` が日本語のコードポイント順でディスク上と不一致 | 起動時に索引を 1 回構築 |
| 18 | コーパスと実装の齟齬 | 存在しない `<ctx:secret>`（24 ファイル）、回さない Round 3/4（23 ファイル）、実装と違う文字数規約（149 ファイル） | 読み込み時に除去。孤児ファイル 8 件と重複 `_base_guides` を削除 |
| 19 | テスト不能 | モジュールグローバルを書き換える設計 | `Settings` を明示的に受け渡し。128 件のテスト |
| 20 | `--roles` の重複が無警告 | 検査なし。戦略が空のまま対局継続 | `validate_role_set` でエラー |

旧版は `archive_run_v1.py` として残してあるので、`tools/eval.py --score-legacy` で
同じ指標を並べて比較できる。

## ログ

- `log/game/<日付>/game_<時刻>.txt` — 人が読む進行ログ
- `log/game/<日付>/game_<時刻>.json` — 評測用（配役・発言・CO・投票・勝敗・呼び出し統計）

## ライセンス

MIT License。`LICENSE` ファイルは未同梱のため、著作権表示はリポジトリ所有者が追加してください。
