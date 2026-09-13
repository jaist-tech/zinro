"""実行時設定。

旧 run.py はモジュール冒頭のグローバル変数を書き換える方式だったため、
テストも並行対局もできなかった。設定は明示的に受け渡す。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .roles import Role

#: 対応する LLM の方言。
PROVIDER_OLLAMA = "ollama"
PROVIDER_OPENAI = "openai"

DEFAULT_MODEL = "qwen3.8:27b"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
#: API キーを読む環境変数。キーを引数やファイルに置くと ``ps`` や
#: リポジトリに漏れるので、環境変数からだけ受け取る。
DEFAULT_API_KEY_ENV = "ZINRO_API_KEY"


@dataclass(slots=True)
class Settings:
    # ---- LLM ----
    #: "ollama"（ローカル）または "openai"（OpenAI 互換 API）。
    provider: str = PROVIDER_OLLAMA
    model: str = DEFAULT_MODEL
    #: 方言の基点となる URL。openai なら ``/v1`` まで含める。
    base_url: str = DEFAULT_OLLAMA_URL
    #: 環境変数から読む。直接書き込むのは避ける。
    api_key: str | None = None
    api_key_env: str = DEFAULT_API_KEY_ENV
    #: リクエストにそのまま混ぜる追加パラメータ。
    #: 事業者ごとに違う指定（思考の抑止など）を、こちらで推測せずに渡せる。
    #: 例: ollama を /v1 経由で使うときの {"think": false}
    extra_body: dict[str, object] = field(default_factory=dict)
    #: 1 リクエストの上限秒数。モデルのロードを含みうるので余裕を持たせる。
    timeout: float = 600.0
    #: モデルを常駐させ、呼び出しごとの再ロードを避ける。
    keep_alive: str = "30m"
    #: 思考モデル（qwen3 系）の思考出力を抑止する。
    think: bool = False
    #: 決定は低温で安定させ、台詞は高温で多様にする。
    temperature_decide: float = 0.3
    temperature_speak: float = 0.85
    num_predict_decide: int = 320
    num_predict_speak: int = 400
    num_ctx: int = 8192

    # ---- ゲームフロー ----
    say_rounds: int = 2
    auto: bool = False
    debug: bool = False
    seed: int | None = None
    fixed_roles: tuple[Role, ...] | None = None
    #: 人間が自分で選んだ役職。指定すると、その役職は必ず場に出る。
    human_role: Role | None = None
    #: 4 役職の抽選時に人狼陣営（人狼 or 狂人）を必ず 1 つ以上含める。
    guarantee_wolf: bool = True
    #: 同票時に決選投票を 1 回行う。
    runoff_on_tie: bool = True

    # ---- 発言の整形 ----
    say_min_chars: int = 100
    say_max_chars: int = 260
    #: 決定 JSON がスキーマ違反・ルール違反だった場合の再試行回数。
    decide_retries: int = 2
    #: 台詞が空・情報漏洩の場合の再試行回数。
    speak_retries: int = 2

    # ---- 難易度（USER への役職開示）----
    disclose: dict[Role, bool] = field(
        default_factory=lambda: {role: False for role in Role}
    )

    # ---- ログ ----
    log_dir: Path = Path("log")

    def __post_init__(self) -> None:
        if self.api_key is None:
            self.api_key = os.environ.get(self.api_key_env) or None

    def divination_visible_to_human(self) -> bool:
        return self.disclose.get(Role.SEER, False)

    @property
    def is_local(self) -> bool:
        return self.provider == PROVIDER_OLLAMA
