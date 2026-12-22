# -*- coding: utf-8 -*-
"""各脚本共用：读写、命题遍历。"""
import csv, io, json, os, sys
csv.field_size_limit(10**8)
def load(p, d=None): return json.load(io.open(p, encoding="utf-8")) if os.path.exists(p) else d
def dump(x, p): os.makedirs(os.path.dirname(p), exist_ok=True); json.dump(x, io.open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
def tsv(p): return list(csv.DictReader((l for l in io.open(p, encoding="utf-8-sig") if not l.startswith("#")), delimiter="," if p.endswith(".csv") else "\t"))
def write_tsv(p, head, rows):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with io.open(p, "w", encoding="utf-8", newline="") as f: w = csv.writer(f, delimiter="\t"); w.writerow(head); w.writerows(rows)
def project():
    """命令行第一个参数是课题目录。返回 (目录, 配置, 命题)。"""
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2: sys.exit("用法：python " + os.path.basename(sys.argv[0]) + " <课题目录>")
    r = os.path.abspath(sys.argv[1]); return r, load(os.path.join(r, "board", "config.json")), load(os.path.join(r, "board", "propositions.json"))
def chains(P): return P["chains"] + P.get("cross", [])
def cards(P):
    """逐张给出 (编号, 类型, 内容)。"""
    for c in chains(P):
        for s in "LIMSHU":
            if c.get(s): yield c["id"] + s, s, c[s]
def sources(x): v = x.get("source") or []; return [v] if isinstance(v, str) else v
