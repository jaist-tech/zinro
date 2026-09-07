"""実行時設定。

旧 run.py はモジュール冒頭のグローバル変数を書き換える方式だったため、
テストも並行対局もできなかった。設定は明示的に受け渡す。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .roles import Role

DEFAULT_MODEL = "qwen3.8:27b"
DEFAULT_HOST = "http://localhost:11434"


@dataclass(slots=True)
class Settings:
    # ---- LLM ----
    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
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

    def divination_visible_to_human(self) -> bool:
        return self.disclose.get(Role.SEER, False)
