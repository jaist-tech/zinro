"""実行時設定。明示的に受け渡し、モジュールグローバルには置かない。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: 対応する LLM の方言。
PROVIDER_OLLAMA = "ollama"
PROVIDER_CUSTOM = "custom"
#: 旧名。設定や保存データに残っていても読めるようにする。
PROVIDER_OPENAI = "openai"

DEFAULT_MODEL = "qwen3.8:27b"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
#: API キーを読む環境変数。キーを引数やファイルに置くと ``ps`` や
#: リポジトリに漏れるので、環境変数からだけ受け取る。
DEFAULT_API_KEY_ENV = "ZINRO_API_KEY"
DEFAULT_RULESET = "onuw"


@dataclass(slots=True)
class Settings:
    # ---- LLM ----
    provider: str = PROVIDER_OLLAMA
    model: str = DEFAULT_MODEL
    #: 方言の基点となる URL。openai なら ``/v1`` まで含める。
    base_url: str = DEFAULT_OLLAMA_URL
    api_key: str | None = None
    api_key_env: str = DEFAULT_API_KEY_ENV
    #: リクエストにそのまま混ぜる追加パラメータ（例: ``{"think": false}``）。
    extra_body: dict[str, object] = field(default_factory=dict)
    timeout: float = 600.0
    keep_alive: str = "30m"
    think: bool = False
    #: 選択（JSON）は低温で安定させ、台詞は高温で多様にする。
    temperature_decide: float = 0.3
    temperature_speak: float = 0.85
    num_predict_decide: int = 320
    num_predict_speak: int = 400
    num_ctx: int = 8192

    # ---- ゲーム ----
    #: 変種の識別子（``zinro.rules.RULESETS`` のキー）。
    ruleset: str = DEFAULT_RULESET
    #: 変種に渡す設定（固定役職、山札、人間の希望役職など）。
    ruleset_options: dict[str, Any] = field(default_factory=dict)
    #: 昼に座席順で全員が話す周回数。
    talk_rounds: int = 2
    #: NPC speech language; rule identifiers and JSON choices remain canonical.
    language: str = "ja"
    #: 全員 NPC の自動対局。
    auto: bool = False
    debug: bool = False
    seed: int | None = None

    # ---- 台詞の整形 ----
    say_min_chars: int = 60
    say_max_chars: int = 260
    #: JSON 応答がスキーマ違反・ルール違反だった場合の再試行回数。
    json_retries: int = 2
    #: 台詞が検査に通らなかった場合の再試行回数。
    speak_retries: int = 2

    log_dir: Path = field(default_factory=lambda: Path("log"))
