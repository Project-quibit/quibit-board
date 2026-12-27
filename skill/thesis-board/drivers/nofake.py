#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
NoFake 驱动（github.com/LagouSage/NoFake，MIT）：调用它的数值核查，把结果变成引文审判和矛盾打假能用的证据。只在本机运行，不发帖、不上传。
  python drivers/nofake.py check                      环境自检
  python drivers/nofake.py claims <课题目录> <刊出数字.csv>   核对百分数、均值、曲线下面积、四格表、P 值能否自洽，写 center/nofake/
  python drivers/nofake.py scan   <课题目录> <清单.json>     扫描公开原表：重复、平移、缩放、错行、随机数，写 center/nofake/
查到的是“对不上”或“太一致”，不是造假定论；共用对照、单位换算、插补都会造成同样的现象，须回原件并看作者说明。
"""
import csv, io, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ENV = os.environ.get("BOARD_TOOLS") or os.path.join(os.path.expanduser("~"), "学术板_驱动环境"); N = os.path.join(ENV, "repo", "NoFake"); PY = next((p for p in (os.path.join(N, ".venv", "Scripts", "python.exe"), os.path.join(N, ".venv", "bin", "python")) if os.path.exists(p)), None)
def run(*a): return subprocess.run([PY, "-B", "-X", "utf8", *a], cwd=N, capture_output=True, encoding="utf-8", errors="replace")
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if not a: sys.exit(__doc__)
    if not PY: sys.exit("没有装 NoFake：在 学术板_驱动环境/repo 下克隆后建 .venv，见 references/drivers.md")
    if a[0] == "check": r = run("nofake.py", "check"); print(r.stdout + r.stderr); sys.exit(r.returncode)
    O = os.path.join(os.path.abspath(a[1]), "center", "nofake"); os.makedirs(O, exist_ok=True); s = os.path.abspath(a[2])
    if a[0] == "claims":
        o = os.path.join(O, "刊出数字核对.csv"); r = run(os.path.join("调查流程", "数值核查", "summaries.py"), s, "--out", o)
        if not os.path.exists(o): sys.exit(r.stdout + r.stderr)
        Z = dict(inconsistent="对不上", compatible="对得上", invalid="录入有误", unresolved="算不出"); X = list(csv.DictReader(io.open(o, encoding="utf-8-sig"))); [print(Z.get(x["status"], x["status"]), x.get("paper"), x["location"], x["kind"], x["calculation"][:120]) for x in X]; print("结果", o)
    elif a[0] == "scan":
        r = run("nofake.py", "scan", s, "--out", O); print(r.stdout[-3000:] + r.stderr[-1500:]); print("退出码", r.returncode, "（2 表示扫完但有缺件，逐项看核查总览.md）" if r.returncode == 2 else "")
if __name__ == "__main__": main()
