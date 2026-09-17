# LLM 駆動ワンナイト人狼

ローカル LLM（Ollama）を NPC にして遊ぶワンナイト人狼。人間 1 人 + NPC 4 人。
GM（司会）の進行、夜の呼びかけ、自由な話し合い、全員同時の投票、種明かしまで、
**線下で真人と遊ぶ手順をそのまま写している**。

2 つの変種が同じ底層で動く。

| 変種 | 内容 |
|------|------|
| `onuw`（既定） | 日本版ワンナイト人狼の標準ルール。人狼 2・占い師 1・怪盗 1・村人 3、余り 2 枚を中央に伏せるので人狼が場にいない夜がある |
| `classic` | zinro 初版のルール。7 役職から 4 枚 + 村長、中央なし、独裁者・狩人・決選投票 |

ルールの正典は [`rule.md`](rule.md)。

## 必要要件

- Python 3.10 以上
- [Ollama](https://ollama.ai/)（`ollama serve` が動いていること）と日本語が実用になるモデル 1 つ

```bash
pip install -r requirements.txt
ollama pull qwen3.8:27b
```

## 遊ぶ

```bash
python run.py                           # 標準ルール。人間の席は抽選
python run.py --my-role 怪盗            # 自分のカードを指定（必ず配られる）
python run.py --variant classic         # 初版のルール
python run.py --auto --seed 42          # 全員 NPC の観戦・再現
python -m web.app                       # ブラウザ UI（http://localhost:7860）
```

話し合いは座席順に全員が話し、それを既定で 2 周する。自分の番が来たら発言を打つ（空なら無言で回す）。
誰かに名指しされていれば、その旨が表示される。

| オプション | 説明 |
|-----------|------|
| `--variant onuw\|classic` | 変種 |
| `--option KEY=VALUE` | 変種の設定。`deck="人狼2 占い師1 怪盗1 村人3"`（onuw、プリセット名 `標準`/`怪盗なし`/`吊人入り` も可）、`roles=人狼,占い師,狩人,村人`（classic）、`guarantee_wolf=false`（classic） |
| `--my-role 役職` | 自分のカード |
| `--rounds N` | 話し合いの周回数（既定 2） |
| `--seed N` | 乱数シード |
| `--auto` | 全員 NPC |
| `--model` / `--provider` / `--base-url` / `--extra` / `--api-key-env` | LLM の接続先。OpenAI 互換 API にも繋げる（キーは環境変数 `ZINRO_API_KEY` から。下の「Gemini を使う」参照） |
| `--history` / `--show ID` / `--resume ID` | 保存された対局の一覧・閲覧・再開 |

### Gemini など外部 API を使う

OpenAI 互換の endpoint ならどこでも繋がる。Gemini の場合:

```bash
export ZINRO_API_KEY=<Google AI Studio の API キー>
python run.py --provider custom \
  --base-url https://generativelanguage.googleapis.com/v1beta/openai \
  --model gemini-3.5-flash-lite
```

Web UI では「プロバイダ」を「カスタム API」にし、接続先に Gemini を選ぶ。
API キーは同じ行の欄に入れるか、サーバーを `ZINRO_API_KEY` を設定して起動しておく。
キーはコマンドライン引数では受け取らない（`ps` とシェル履歴に残るため）。
相手が知らないフィールド（Gemini は `seed`）を 400 で拒否したら、そのフィールドを落として以後送らない。

### vLLM でローカル推論（DGX Spark で確認）

Ollama より速い。GB10 で Nemotron 3.5 Lightning（30B MoE、3B 活性、NVFP4）が
生成 40 tok/s 前後、1 局 1 周が 15 秒ほどで回る（qwen3.8:27b は Ollama で 5〜13 tok/s）。

```bash
python3 -m venv ~/.venv-vllm && ~/.venv-vllm/bin/pip install vllm ninja
tools/serve_vllm.sh                      # モデルの取得と起動。初回は JIT コンパイルで 30〜40 分かかる
python run.py --provider custom --base-url http://127.0.0.1:8000/v1 --model nemotron-3.5-lightning
```

Web UI では「プロバイダ」を「カスタム API」にすると、動いている vLLM を見つけてモデル一覧を出す。
つまずきどころは `tools/serve_vllm.sh` のコメントにまとめてある。

## 仕組み

```
zinro/
  core/                変種に依存しない中核
    table.py           卓: 座席・カード（各自 + 中央）・夜に告げられた事実・会話・票
    ruleset.py         変種が満たす契約: RoleSpec / Step / Resolution / Outcome
    engine.py          GM。配る → 夜（Step の列）→ 話し合い → 投票 → 解決 → 種明かし
    agent.py           NPC。口を開き、発言から主張を抜き出し、ルール違反なら言い直す
    prompts.py         プロンプト。文言はすべて Ruleset から受け取る
    events.py          UI との唯一の契約。全部 JSON にできる
    store.py session.py  保存・再開、UI 向けの畳み込み
  rules/
    classic.py         初版のルール
    onuw.py            標準ルール
  llm.py guard.py logbook.py strategy.py
web/app.py             Gradio（開発・確認用）
```

設計の要点:

- **エンジンは役職名を知らない。** 夜の手順は `Ruleset.night_steps` が返す `Step` の列で、
  誰が行動し GM が何と言い何を選ばせるかが値として入っている。人間ならその `Step` が
  `Prompt` になり、NPC なら LLM への問いになる。投票の解決も `Resolution` という値で、
  決選投票や処刑後の能力（狩人）はその中の `runoff` / `followup` で表す。
- **陣営は朝の時点のカードで決まる。** 怪盗に人狼を取られた人は村人陣営になり、取った怪盗は人狼陣営になる。
- **人間と NPC は同じ道を通る。** 発言はどちらも記録され、同じ抽出で「何を名乗り、何をしたと言ったか」が
  主張として卓に載る。NPC にだけ、村人陣営だと信じている者は嘘をつかないという制約を掛ける。
- **人間の席に印を付けない。** 座席は A〜E で、人間がどこに座るかは抽選。旧版の「USER」のように人間だけ異質な名前だと LLM が根拠なくその席を疑う。選択肢は毎回並べ替える。
- **話し合いは座席順の線形な流れ。** 発言権の駆け引きは作らない。名指しは記録され、次の話者への指示に使うだけ。
- **保存は卓そのもの。** 進行位置はデータから導けるので、途中で落ちても続きから遊べる。

### 変種を足す

`zinro/rules/` に `Ruleset` の派生を 1 ファイル書き、`rules/__init__.py` の `RULESETS` に登録する。
実装するのは配役、ルール文、夜の手順、主張の欄と検査、投票の選択肢、解決、勝敗。
エンジン・UI・保存には手を入れない。

## テスト

```bash
.venv/bin/python -m pytest      # LLM も GPU も不要（tests/fake_llm.py が代役）
```

## 評測

```bash
python tools/eval.py --games 10 --variant onuw --model qwen3.8:27b --out eval_onuw.json
python tools/eval.py --score log/game        # 保存済みの記録だけを採点
```

陣営別の勝率、処刑なしの割合、票の集中度、主張として記録できた発言の割合、
言い直し回数、所要時間を出す。

## ログ

- `log/game/<日付>/game_<時刻>.txt` — GM の言葉と会話を人が読む形で
- `log/game/<日付>/game_<時刻>.json` — 卓の全状態。再開と評測に使う

## 歴史

- `combos_4/` と `_base_guides/` は初版のために書かれた戦略コーパスで、いまは `classic` 変種だけが参考文として読む。
- 初版のモノリス、v2（決定を先に確定して台詞に言い換える二段構成）の設計と計測、コーパスの生成指示書は git の履歴にある。
  実際に遊んだ結果、決定を先に固定すると NPC が説得されなくなるため、v3 で「先に話し、主張を後から抜き出す」形に変えた。

## ライセンス

MIT License。

## 新しい立体テーブル UI

```bash
pip install -r requirements.txt
python -m web.server
# http://localhost:7862 （0.0.0.0 で待ち受け）
```

深い紺と金色のテーブル、5 人の座席、中央カード、非公開の役職カード、
ストリーミング会話、投票、結果の公開を備えています。スマートフォンにも対応。
既存の Gradio UI は引き続き `python -m web.app` で起動できます。

- 既定の表示言語は **日本語**。ヘッダーで中文 / English に切り替えられます。
- AI の会話言語は対局設定で指定します。対局の途中では変わらず、保存・再開時も維持します。
- 標準の操作・司会文は翻訳対応。拡張ルールの未翻訳文、ルール原文、過去ログは原文で表示します。
- 設定の「接続を確認」でモデルを取得できます。このマシンの vLLM は
  カスタム API、`http://127.0.0.1:8000/v1`、`nemotron-3.5-lightning` で利用できます。
- ブラウザーを再読み込みしても、サーバーが動いていれば同じ対局へ戻れます。
  「保存して席を離れる」の後、対局の記録から再開できます。
- `ZINRO_HOST` / `ZINRO_PORT` / `ZINRO_LOG_DIR` で待ち受け先と保存先を変更できます。
- セッションはプロセス内にあるため **1 worker** で起動してください。
  ローカル・信頼済みネットワーク向けの共有履歴 UI です。アカウント分離は実装していません。

構成と拡張方法は [`docs/tabletop.md`](docs/tabletop.md)、確認結果は [`design-qa.md`](design-qa.md)。

### 新 UI のテスト

```bash
.venv/bin/python -m pytest
cd tools/browser
npm ci
npx playwright install chromium
npm test
# 実モデルを呼び出す検証（ローカル vLLM と web.server が必要）:
node real-smoke.mjs
```

通常のブラウザーテストは一時保存先と FakeClient を使用し、GPU も API キーも不要です。
