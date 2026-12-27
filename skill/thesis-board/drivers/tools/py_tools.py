#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""五个 Python 开源工具的调用。用驱动环境里的 Python 运行：python py_tools.py 工具名 仓库目录 输入 输出.json"""
import collections, io, json, os, sys, warnings
warnings.filterwarnings("ignore"); sys.stdout.reconfigure(encoding="utf-8"); sys.dont_write_bytecode = True; tool, repo, src, out = sys.argv[1:5]
def save(**k): json.dump(k, io.open(out, "w", encoding="utf-8"), ensure_ascii=False, default=lambda x: x.item() if hasattr(x, "item") else str(x)); print({a: (len(b) if hasattr(b, "__len__") and not isinstance(b, str) else b) for a, b in k.items()})
if tool == "litstudy":
    import litstudy  # 引文匹配要逐条联网，这里只用主题模型
    D = litstudy.load_scopus_csv(src); C = litstudy.build_corpus(D, ngram_threshold=0.8, min_docs=8); m = litstudy.train_nmf_model(C, 20, seed=0, max_iter=300); W = m.doc2topic.argmax(1); n = collections.Counter(int(x) for x in W)
    save(version="1.0.6", docs=len(D), topics=[dict(id=i, n=n[i], words=[str(w) for w in m.best_tokens_for_topic(i, limit=8)], top=[D[int(j)].title for j in m.best_documents_for_topic(i, limit=3)]) for i in range(20)])
if tool == "metaknowledge":
    import metaknowledge as mk
    import networkx as nx; nx.Graph.node = property(lambda g: g.nodes)  # 原包按旧版 networkx 写
    mk.VERBOSE_MODE = False; R = mk.RecordCollection(src); r = R.rpys(minYear=1900, maxYear=2026); G = R.networkCoCitation(); G = mk.dropEdges(G, minWeight=5, dropSelfLoops=True) or G; w = R.networkMultiMode("AU", "DE"); T = sorted(zip(r["rank"], r["year"], r["count"], r["abs-deviation"]))
    save(version=mk.__version__, records=len(R), rpys=[dict(year=y, count=c, dev=d) for k, y, c, d in T if k and d > 0][-25:], rpys_all=[dict(year=y, count=c) for y, c in zip(r["year"], r["count"])], cocite_nodes=G.number_of_nodes(), cocite_edges=G.number_of_edges(), author_word_nodes=w.number_of_nodes())
if tool == "tethne":
    sys.path.insert(0, repo); import networkx as nx, tethne
    from tethne.readers import wos
    from tethne.networks import authors, papers
    C = wos.read(src); b = papers.bibliographic_coupling(C, min_weight=5); a = authors.coauthors(C, min_weight=2); big = sorted(nx.connected_components(a), key=len, reverse=True); bc = nx.betweenness_centrality(a.subgraph(big[0])); Y = collections.Counter(p.date for p in C)
    save(records=len(C), years=len(Y), coupling_nodes=b.number_of_nodes(), coupling_edges=b.number_of_edges(), coauthor_nodes=a.number_of_nodes(), coauthor_edges=a.number_of_edges(), groups=[len(x) for x in big[:10]], brokers=[dict(author=" ".join(k) if isinstance(k, tuple) else str(k), betweenness=round(v, 4)) for k, v in sorted(bc.items(), key=lambda q: -q[1])[:10]])
if tool == "pybibx":
    sys.path.insert(0, repo)
    try: from pybibx.base import pbx_probe
    except ImportError as e:
        if "pbx_probe" not in str(e): raise
        from pybibx.base.pbx import pbx_probe
    b = io.StringIO(); so = sys.stdout; sys.stdout = b
    try:
        p = pbx_probe(file_bib=src, db="scopus", del_duplicated=False); J = {}
        ttl = [str(x) for x in p.data["title"]]
        for k, f in dict(burst=lambda: p.burst_detection(source="kwa", min_frequency=10, topn=40, view=None, verbose=False), mainpath=lambda: p.main_path_analysis(method="spc"), disruption=lambda: p.disruption_index(min_future_citers=3)).items():
            try: v = f(); J[k] = v.to_dict("records") if hasattr(v, "to_dict") else [x.to_dict("records") if hasattr(x, "to_dict") else x for x in v] if isinstance(v, (tuple, list)) else v
            except Exception as e: J[k + "_error"] = repr(e)[:300]
    finally: sys.stdout = so
    J["path"] = [dict(title=ttl[int(i)], year=str(p.data["year"].iloc[int(i)])) for i in (J.pop("mainpath", None) or {}).get("path", [])]
    d = J.pop("disruption", None) or []; J["disruption"] = sorted((dict(title=ttl[int(x["Paper ID"])], year=x["Year"], cd=x["Disruption Index"], citers=x["N Future Citers"]) for x in d if x.get("Valid") and x["N Future Citers"] >= 20), key=lambda x: -x["cd"])[:15]
    save(records=int(p.data.shape[0]), log=b.getvalue()[-800:], **J)
