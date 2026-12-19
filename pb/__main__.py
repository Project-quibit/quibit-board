# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import sys

from .cli import main

# ----2026-12-19 12:40 输出给 agent 的管道统一 UTF-8，Windows 默认 GBK 会让 --json 读不出来 PB-91-10s
if not sys.stdout.isatty():
    sys.stdout.reconfigure(encoding="utf-8")
# ----2026-12-19 12:40 输出给 agent 的管道统一 UTF-8，Windows 默认 GBK 会让 --json 读不出来 PB-91-10e
sys.exit(main())
