"""対局ログ。

旧実装は ``CURRENT_LOG_PATH`` というモジュールグローバルに 1 本のパスを持ち、
``CLEAR_LOG_ON_START`` / ``LOG_TYPE_DEBUG`` / ``LOG_TYPE_SYSTEM`` は
定義されただけで使われていなかった。ここでは人間が読むテキストログと、
評測が読む JSON を 1 対局ごとに書き出す。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class GameLog:
    def __init__(self, base_dir: Path, kind: str = "game") -> None:
        now = datetime.now()
        self.dir = Path(base_dir) / kind / now.strftime("%Y%m%d")
        self.dir.mkdir(parents=True, exist_ok=True)
        stamp = now.strftime("%H%M%S")
        self.text_path = self.dir / f"game_{stamp}.txt"
        self.json_path = self.dir / f"game_{stamp}.json"
        self.started_at = now
        self._lines: list[str] = []
        self.meta: dict[str, Any] = {}
        self.write(f"# ワンナイト人狼 ゲームログ")
        self.write(f"# 開始時刻: {now:%Y-%m-%d %H:%M:%S}")

    def write(self, line: str) -> None:
        self._lines.append(line.rstrip("\n"))
        with self.text_path.open("a", encoding="utf-8") as handle:
            handle.write(line.rstrip("\n") + "\n")

    def section(self, title: str) -> None:
        self.write(f"=== {title} ===")

    def dump_json(self, payload: dict[str, Any]) -> None:
        """進行状況を書き出す。

        増分保存では毎回いまの全体像を書くので、以前の内容へ**マージしない**。
        マージすると、決着が付く前の古い ``outcome`` などが残ってしまう。
        書き込み中に落ちても元が壊れないよう、一時ファイル経由で置き換える。
        """
        self.meta = payload
        tmp = self.json_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self.json_path)

    @classmethod
    def reopen(cls, json_path: Path) -> "GameLog":
        """既存の対局ログを、追記できる形で開き直す。"""
        log = cls.__new__(cls)
        log.dir = json_path.parent
        log.json_path = json_path
        log.text_path = json_path.with_suffix(".txt")
        log.started_at = datetime.now()
        log._lines = []
        log.meta = {}
        log.write(f"# --- 再開: {datetime.now():%Y-%m-%d %H:%M:%S} ---")
        return log
