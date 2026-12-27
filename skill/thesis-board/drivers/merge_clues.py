#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
合并各驱动的线索。用法：python drivers/merge_clues.py <课题目录>
文献按编号、DOI、题名归并；主题按关键词归并，长词归到其中已有的短词（childhood sleep → sleep）。
写出 literature/drivers/合并线索.tsv 和 .json：kind、text、tools、n_tools、ids、why。
注意：各工具读的是同一份语料，几个工具同时指出只说明这条线索不依赖某一种算法，不等于几份独立证据，更不能当作结论。
"""
import collections, glob, io, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); import corpus
KIND = {"桥接文献": "桥接文献", "唯一连接点": "桥接文献", "重要而未成熟的主题": "薄弱主题", "文献偏少的主题": "薄弱主题", "新近主题": "新近主题", "突现词": "新近主题", "上升主题": "新近主题", "新出现的主题": "新近主题", "引文年份峰": "历史根源", "题录缺失": "题录缺失"}
ORDER = "漏收文献 薄弱主题 新近主题 桥接文献 历史根源 题录缺失".split(); NOTE = "各工具读的是同一份语料，共同指出不等于独立证据；线索须回原文核对后才能改动白板。"
kind = lambda c: "漏收文献" if c["kind"].startswith("漏收") else "历史根源" if c["kind"] == "主路径" and (c.get("year") or 9999) < 2000 else KIND.get(c["kind"])
N = lambda s: re.sub(r"\W+", "", (s or "").lower())
def stem(t): return " ".join(re.sub(r"(?<=[a-z]{3})s$", "", w) for w in re.findall(r"[a-z0-9\-]+", t.lower().replace("_", " ")))
LOOSE = set("body long short term early late level maternal paternal family social treatment functioning resistance management problem movement leg daytime serum deficiency zinc dose pediatric birth weight use".split())
def papers(C):
    """并查集：编号、DOI、题名任一相同即同一篇"""
    U = {}
    def find(x):
        while U.setdefault(x, x) != x: x = U[x]
        return x
    for t, c in C:
        K = [i for i in c["ids"]] + (["d" + c["doi"].lower()] if c.get("doi") else []) + ["t" + N(c["text"])]; [U.__setitem__(find(k), find(K[0])) for k in K[1:]]
    G = collections.defaultdict(list); [G[find((c["ids"] + ["t" + N(c["text"])])[0])].append((t, c)) for t, c in C]; return [(max((c["text"] for _, c in g), key=len), g) for g in G.values()]
def topics(C):
    n = collections.Counter(); W = []
    for t, c in C: k = {stem(x): x for x in (c.get("terms") or [c["text"]])[:3]}; W.append((t, c, k)); n.update(list(k))
    T = {k for k in n if k not in LOOSE and len(k) > 3}; root = {}
    for k in T: a = set(k.split()); s = [q for q in T if q != k and set(q.split()) < a]; root[k] = min(s, key=lambda q: (len(q.split()), len(q), q)) if s else k
    for k in T:
        while root[root[k]] != root[k]: root[k] = root[root[k]]
    G = collections.defaultdict(list); L = collections.defaultdict(collections.Counter)
    for t, c, k in W:
        for r in {root[x] for x in k if x in T}: G[r].append((t, c))
        for x in k:
            if x in T: L[root[x]][k[x]] += 1 + (x == root[x]) * 100
    return [(L[r].most_common(1)[0][0], g) for r, g in G.items()]
def merge(R):
    B = collections.defaultdict(list); [B[kind(c)].append((r["tool"], c)) for r in R for c in r["clues"] if kind(c)]; O = []
    for k in ORDER:
        for text, g in (topics if "主题" in k else papers)(B[k]):
            T = list(dict.fromkeys(t for t, _ in g)); O.append(dict(kind=k, text=text, tools=T, n_tools=len(T), ids=list(dict.fromkeys(i for _, c in g for i in c["ids"])), why=list(dict.fromkeys(f"{t}：{c['why']}" for t, c in g)), score=max(c["score"] for _, c in g)))
    return sorted(O, key=lambda o: (ORDER.index(o["kind"]), -o["n_tools"], -o["score"], o["text"]))
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); root = os.path.abspath(sys.argv[1]); D = os.path.join(root, "literature", "drivers"); R = [json.load(io.open(f, encoding="utf-8")) for f in sorted(glob.glob(os.path.join(D, "*.json"))) if os.path.basename(f) != "合并线索.json"]; R = [r for r in R if r.get("clues") and r.get("ok", True)]
    P = corpus.load(root); O = merge(R); bad = [o["text"] for o in O if o["kind"] == "漏收文献" and set(o["ids"]) & set(P)]; assert not bad, ("已在库内却报漏收", bad[:3])
    json.dump(dict(note=NOTE, clues=O), io.open(os.path.join(D, "合并线索.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1); q = lambda s: str(s).replace("\t", " ").replace("\n", " ")
    io.open(os.path.join(D, "合并线索.tsv"), "w", encoding="utf-8", newline="\n").write("\n".join(["类型\t内容\t工具数\t工具\t编号\t依据"] + ["\t".join(map(q, (o["kind"], o["text"], o["n_tools"], "、".join(o["tools"]), " ".join(o["ids"]), "；".join(o["why"])))) for o in O]) + "\n")
    print("读入工具", len(R), "条目", len(O), dict(collections.Counter(o["kind"] for o in O))); [print(o["kind"], o["n_tools"], o["text"][:110], "|", "、".join(o["tools"])) for k in ORDER for o in [o for o in O if o["kind"] == k][:8]]; print(NOTE)
