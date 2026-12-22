#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
看结果之前锁定检验方案：写下哈希与 UTC 时间。已锁定的不覆盖；要改就另写「方案修订」文件，说明改了什么、为什么、当时看过哪些结果。
用法：python lock_plan.py <方案.md>
"""
import datetime, hashlib, os, sys
sys.stdout.reconfigure(encoding="utf-8"); p = sys.argv[1]; q = os.path.splitext(p)[0] + ".sha256"; h = hashlib.sha256(open(p, "rb").read()).hexdigest()
if os.path.exists(q): old = open(q, encoding="utf-8").read(); sys.exit(("内容未变\n" if old.split()[0] == h else "方案在锁定后被改动，请恢复原文并另写修订文件\n") + old)
open(q, "w", encoding="utf-8", newline="\n").write(f"{h} *{os.path.basename(p)}\n{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}\n"); print("已锁定", q, h[:16])
