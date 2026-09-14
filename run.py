#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""エントリポイント。実体は ``zinro.cli``。

``python run.py`` で標準ルールのワンナイト人狼、``--variant classic`` で
初版のルールが遊べる。
"""

from zinro.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
