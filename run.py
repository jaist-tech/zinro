#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""後方互換のためのエントリポイント。

実体は ``zinro.cli``。README と Qiita 記事に載っている
``python run.py --auto`` / ``--debug`` / ``--model`` / ``--roles`` は
そのまま動作する。旧バージョンは ``archive_run_v1.py`` に残してある。
"""

from zinro.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
