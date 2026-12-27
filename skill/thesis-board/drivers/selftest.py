#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""离线自测，几秒完成，不需要驱动环境。用法：python drivers/selftest.py
用 14 篇合成文献测：格式写出读回、各闭源接口、线索结构、合并。只证明文件能往返，不证明已在各软件里打开过。"""
import glob, io, json, os, sys, tempfile
sys.stdout.reconfigure(encoding="utf-8"); HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); import formats as F, merge_clues as M, run as R
bad = []; tot = [0]
def T(n, a, b=True):
    tot[0] += 1
    if a != b: bad.append(n); print("失败", n, repr(a)[:160], "应为", repr(b)[:80])
W = "sleep obesity sleep epilepsy migraine eczema anxiety smoking genetics iron growth injury pain diabetes".split(); ids = [f"W{9000 + i}" for i in range(14)]
P = {k: dict(title=f"Myopia and {W[i]} in a cohort: “study” number {i}, part A", year=2000 + i, authors=["Zoë Müller" if i < 2 else f"Ann Author{i}", "Bo Li"], affs=["Uni X", ""], countries=["SE"], journal="Journal of Tests & Trials", doi=f"10.1000/xyz.{i}" if i != 5 else "", pmid=str(100 + i), type="article", volume=str(i), issue="1", pages=f"{i}1-{i}9", abstract="Quoted \"text\", commas; semicolons.\nNew line {braces}.", keywords=["myopia", W[i], "sleep" if i % 2 else "obesity"], cited=i * 3, refs=ids[:i]) for i, k in enumerate(ids)}
with tempfile.TemporaryDirectory() as d:
    q = lambda f: os.path.join(d, f); N, E = F.cite_net(P); cN, cE = F.cocite(P, P, 2, 2); kN, kE = F.coword(P, 2, 2); T("引文边数", len(E), 91); T("共被引有点有边", bool(cN and cE)); T("共词", "sleep" in kN and bool(kE)); [v.update(cluster=1 + i % 3, x=i / 10, y=-i / 10) for i, v in enumerate(N.values())]
    for nm, f, e in (("GEXF", F.gexf(N, E, q("a.gexf")), 91), ("GraphML", F.graphml(N, E, q("a.graphml")), 91), ("Pajek", F.pajek(N, E, q("a.net")), 91), ("VOS JSON", F.vos(N, E, q("v")), 91), ("VOS map", q("v_map.txt"), 0), ("RIS", F.ris(P, q("a.ris")), 0), ("CSV", F.scopus(P, q("a.csv")), 0)):
        r = F.read_any(f); L = F.match(r["nodes"], P); T(nm + " 条目", len(r["nodes"]), 14); T(nm + " 边", r["edges"], e); T(nm + " 对回语料", len(L), 14)
        if nm in ("GEXF", "GraphML", "VOS JSON", "VOS map"): T(nm + " 聚类保留", all(float(v) == N[k]["cluster"] for k, v in L.items()) and len(L) > 10)
    t = io.open(F.wos(P, q("w.txt")), encoding="utf-8-sig").read(); T("WoS 记录", t.count("\nER\n"), 14); T("WoS 引文数", sum(int(x) for x in __import__("re").findall(r"(?m)^NR (\d+)", t)), 91); T("NWB", io.open(F.nwb(N, E, q("n.nwb")), encoding="utf-8").read().count("\n"), 14 + 91 + 4); T("DOI 清单", len(io.open(F.dois(P, q("d.txt"))).read().split()), 13)
    T("CiteSpace 式标签", len(F.match([dict(label="AUTHOR3 A, 2003, J TESTS, V3, P31, DOI 10.1000/xyz.3"), dict(label="Author5 A (2005)")], P)), 2); T("重名不硬配", len(F.match([dict(label="Nobody (2003)")], P)), 0)
    os.makedirs(q("literature")); json.dump(dict(papers=P), io.open(q("literature/corpus.json"), "w", encoding="utf-8")); io.open(q("literature/topic.txt"), "w").write("myopi"); R.load(d); R.prep(); a = os.path.getmtime(R.w("wos.txt")); R.prep(); T("语料没变不重写", os.path.getmtime(R.w("wos.txt")), a); T("无残留临时目录", glob.glob(R.w("_new*")), []); T("检索词不算主题", [R.generic(x) for x in ("myopia", "Myopia disorders", "children", "sleep", "sleep")], [True, True, True, False, False])
    T("开源驱动数", len(R.OPEN), 14); T("闭源接口数", len(R.CLOSED), 11); json.dump([N, E], io.open(R.w("cocite.json"), "w", encoding="utf-8"))
    for n in R.CLOSED:
        O = R.export(n); T(n + " 写出", bool(O) and all(os.path.getsize(f) > 50 for f in O))
        for f in O:
            if "savedrecs" in f or "download_1" in f or f.endswith(("_network.txt", "doi.txt")): continue
            st, C = R.read_back(n, f); T(n + " 读回 " + os.path.basename(f), st["matched"], 14); T(n + " 线索字段", all({"kind", "text", "why", "ids", "score", "terms"} <= set(c) for c in C))
    io.open(q("x.csv"), "w", encoding="utf-8").write("Title,DOI,Year\nA completely different paper on sleep,10.9/zz,2011\n"); st, C = R.read_back("litmaps", q("x.csv")); T("库外条目记为漏收", [c["kind"] for c in C], ["漏收：外部软件给出"])
    S, C = R.sci2.__wrapped__() if hasattr(R.sci2, "__wrapped__") else R.sci2(); T("Sci2 文件", S, dict(nodes=14, edges=91))
mk = R.clue; Q = [dict(tool="甲", clues=[mk("漏收：被多篇引用", "Some missing paper about sleep", "x", ["W1"], doi="10.1/a"), mk("重要而未成熟的主题", "x", "弱", terms=["childhood sleep", "iron"])]), dict(tool="乙", clues=[mk("漏收：共同引用", "Some Missing Paper About Sleep.", "y", ["W2"], doi="10.1/A"), mk("文献偏少的主题", "y", "少", terms=["sleep", "serum"]), mk("桥接作者", "某人", "z")])]
O = M.merge(Q); T("同一文献归并", [(o["n_tools"], sorted(o["ids"])) for o in O if o["kind"] == "漏收文献"], [(2, ["W1", "W2"])]); T("同一主题归并", [(o["text"], o["n_tools"]) for o in O if o["kind"] == "薄弱主题"][0], ("sleep", 2)); T("不归类的不混入", len(O), 3)
print(f"通过 {tot[0] - len(bad)}/{tot[0]}"); sys.exit(bool(bad))
