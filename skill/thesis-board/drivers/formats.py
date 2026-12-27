# -*- coding: utf-8 -*-
"""统一语料与各软件文件格式的互转。写：WoS 纯文本、Scopus CSV、RIS、BibTeX、GEXF、GraphML、Pajek、NWB、VOSviewer 三种、DOI 清单。读：同类文件与各闭源软件的聚类或清单导出。"""
import collections, csv, io, itertools, json, math, os, re, unicodedata
import xml.etree.ElementTree as ET
asc = lambda s: unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
def au(n):
    """姓在前、名取首字母：Joseph Biederman → Biederman, J"""
    q = n.replace(".", " ").split(); return n if len(q) < 2 else q[-1] + ", " + "".join(x[0] for x in q[:-1])
def pg(p): q = (p.get("pages") or "").split("-"); return q[0], q[-1] if len(q) > 1 else q[0]
J9 = lambda s: re.sub(r"[^A-Z0-9 ]", "", asc(s).upper())[:29].strip()
def cr(p):
    """WoS 引文串：作者 年 刊 卷 页 DOI"""
    a = au(p["authors"][0]) if p["authors"] else "[Anonymous]"; b = [asc(a).replace(",", ""), str(p["year"] or ""), J9(p["journal"]) or "UNKNOWN"]
    b += ["V" + p["volume"]] if p["volume"] else []; b += ["P" + pg(p)[0]] if pg(p)[0] else []; b += ["DOI " + p["doi"]] if p["doi"] else []; return ", ".join(b)
TY = {"article": "Article", "review": "Review", "preprint": "Article", "book-chapter": "Article; Book Chapter", "letter": "Letter", "editorial": "Editorial Material"}
def wos(P, f, ref=None):
    """ref：编号→题录，可含语料外的参考文献"""
    ref = ref or P; o = ["\ufeffFN Clarivate Analytics Web of Science", "VR 1.0"]
    def tag(t, v): v = [x for x in v if x]; o.extend((t if i == 0 else "  ") + " " + x for i, x in enumerate(v))
    for k, p in P.items():
        C = [cr(ref[r]) for r in p["refs"] if r in ref and ref[r]["title"]]; tag("PT", ["J"]); tag("AU", [au(a) for a in p["authors"]] or ["[Anonymous]"]); tag("AF", p["authors"] and [", ".join((a.split()[-1], " ".join(a.split()[:-1]))) if " " in a else a for a in p["authors"]] or ["[Anonymous]"])
        tag("TI", [asc(p["title"])]); tag("SO", [asc(p["journal"]).upper() or "UNKNOWN"]); tag("LA", ["English"]); tag("DT", [TY.get(p["type"], "Article")]); tag("DE", ["; ".join(asc(x) for x in p["keywords"][:8])]); tag("ID", ["; ".join(asc(x).upper() for x in p["keywords"][:8])]); tag("AB", [asc(p["abstract"])])
        tag("C1", [f"[{', '.join((a.split()[-1], ' '.join(a.split()[:-1])))}] {asc(b)}, {c}." for a, b, c in zip(p["authors"], p["affs"], (p["countries"] or ["Unknown"]) * 99) if b and " " in a][:8]); tag("CR", C); tag("NR", [str(len(C))]); tag("TC", [str(p["cited"])]); tag("J9", [J9(p["journal"]) or "UNKNOWN"]); tag("PY", [str(p["year"] or "")]); tag("VL", [p["volume"]]); tag("IS", [p["issue"]]); tag("BP", [pg(p)[0]]); tag("EP", [pg(p)[1]]); tag("DI", [p["doi"]]); tag("PM", [p["pmid"]]); tag("UT", ["WOS:" + k]); o += ["ER", ""]
    o.append("EF"); io.open(f, "w", encoding="utf-8", newline="\n").write("\n".join(o)); return f
def scopus(P, f, ref=None):
    ref = ref or P; H = "Authors|Author full names|Author(s) ID|Title|Year|Source title|Volume|Issue|Art. No.|Page start|Page end|Page count|Cited by|DOI|Link|Affiliations|Authors with affiliations|Abstract|Author Keywords|Index Keywords|References|Correspondence Address|Editors|Publisher|ISSN|ISBN|CODEN|PubMed ID|Language of Original Document|Abbreviated Source Title|Document Type|Publication Stage|Open Access|Source|EID".split("|")
    with io.open(f, "w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h, quoting=csv.QUOTE_ALL); w.writerow(H)
        for k, p in P.items():
            a, z = pg(p); A = "; ".join(au(x).replace(",", "") + "." for x in p["authors"]) or "Anon."; c = (p["countries"] or ["Unknown"])[0]; R = "; ".join(f"{', '.join(au(x) + '.' for x in ref[r]['authors'][:3])}, {ref[r]['title']}, {ref[r]['journal']}, {ref[r]['volume']}, ({ref[r]['year']})" for r in p["refs"] if r in ref and ref[r]["title"] and ref[r]["authors"])
            w.writerow([A, "; ".join(f"{au(x)} ({i})" for i, x in enumerate(p["authors"])), "; ".join(str(i) for i in range(len(p["authors"]))), p["title"], p["year"] or "", p["journal"], p["volume"], p["issue"], "", a, z, "", p["cited"], p["doi"], "https://openalex.org/" + k, "; ".join(f"{x}, {c}" for x in p["affs"] if x), "; ".join(f"{au(x)}., {y}, {c}" for x, y in zip(p["authors"], p["affs"])), p["abstract"], "; ".join(p["keywords"]), "; ".join(p["keywords"]), R, "", "", "", "", "", "", p["pmid"], "English", J9(p["journal"]).title(), TY.get(p["type"], "Article").split(";")[0], "Final", "", "Scopus", "2-s2.0-" + k])  # ScientoPy 只收 2- 开头的编号
    return f
def ris(P, f):
    o = []
    for k, p in P.items():
        a, z = pg(p); o += ["TY  - JOUR"] + ["AU  - " + au(x) for x in p["authors"]] + [f"{t}  - {v}" for t, v in (("TI", p["title"]), ("T2", p["journal"]), ("PY", p["year"]), ("VL", p["volume"]), ("IS", p["issue"]), ("SP", a), ("EP", z), ("DO", p["doi"]), ("AB", p["abstract"]), ("ID", k)) if v] + ["KW  - " + x for x in p["keywords"]] + ["ER  - ", ""]
    io.open(f, "w", encoding="utf-8", newline="\r\n").write("\n".join(o)); return f
def dois(P, f): io.open(f, "w", encoding="utf-8").write("\n".join(p["doi"] for p in P.values() if p["doi"])); return f
# ---------- 网络：nodes {编号: {label, year, weight, cluster?, x?, y?}}，edges [(a, b, w)]
def cite_net(P, keep=None): return {k: dict(label=(p["authors"][0].split()[-1] if p["authors"] else "?") + f" ({p['year']})", title=p["title"], year=p["year"] or 0, weight=p["cited"], doi=p["doi"]) for k, p in P.items() if not keep or k in keep}, [(k, r, 1) for k, p in P.items() if not keep or k in keep for r in p["refs"] if r in P and (not keep or r in keep)]
def cocite(P, ref, least=20, link=5):
    """共被引网络：节点为语料内被引不少于 least 次的文献，边以余弦强度计权"""
    n = collections.Counter(r for p in P.values() for r in set(p["refs"])); K = {k for k, v in n.items() if v >= least and k in ref}; e = collections.Counter(q for p in P.values() for q in itertools.combinations(sorted(K & set(p["refs"])), 2))
    N, _ = cite_net({k: ref[k] for k in K}); [N[k].update(weight=n[k]) for k in N]; return N, [(a, b, round(v / math.sqrt(n[a] * n[b]), 4)) for (a, b), v in e.items() if v >= link]
def coword(P, least=15, link=5):
    n = collections.Counter(x for p in P.values() for x in set(p["keywords"])); K = {k for k, v in n.items() if v >= least}; e = collections.Counter(q for p in P.values() for q in itertools.combinations(sorted(K & set(p["keywords"])), 2)); yr = collections.defaultdict(list)
    for p in P.values(): [yr[x].append(p["year"]) for x in set(p["keywords"]) & K if p["year"]]
    return {k: dict(label=k, year=round(sum(yr[k]) / len(yr[k])), weight=n[k]) for k in K}, [(a, b, v) for (a, b), v in e.items() if v >= link]
def idx(N): return {k: i + 1 for i, k in enumerate(N)}
def gexf(N, E, f, directed=False):
    g = ET.Element("gexf", xmlns="http://gexf.net/1.3", version="1.3"); q = ET.SubElement(g, "graph", defaultedgetype="directed" if directed else "undirected"); t = ET.SubElement(q, "attributes", {"class": "node"}); [ET.SubElement(t, "attribute", id=a, title=a, type="double") for a in ("weight", "year", "cluster")]; [ET.SubElement(t, "attribute", id=a, title=a, type="string") for a in ("title", "doi")]; n = ET.SubElement(q, "nodes"); e = ET.SubElement(q, "edges")
    for k, v in N.items(): x = ET.SubElement(ET.SubElement(n, "node", id=k, label=v["label"]), "attvalues"); [ET.SubElement(x, "attvalue", {"for": a, "value": str(v.get(a) or 0)}) for a in ("weight", "year", "cluster")]; [ET.SubElement(x, "attvalue", {"for": a, "value": v[a]}) for a in ("title", "doi") if v.get(a)]
    for i, (a, b, w) in enumerate(E): ET.SubElement(e, "edge", id=str(i), source=a, target=b, weight=str(w))
    ET.ElementTree(g).write(f, encoding="utf-8", xml_declaration=True); return f
def graphml(N, E, f, directed=False):
    g = ET.Element("graphml", xmlns="http://graphml.graphdrawing.org/xmlns"); [ET.SubElement(g, "key", {"id": a, "for": w, "attr.name": a, "attr.type": t}) for a, w, t in (("label", "node", "string"), ("title", "node", "string"), ("doi", "node", "string"), ("year", "node", "double"), ("weight", "node", "double"), ("cluster", "node", "double"), ("w", "edge", "double"))]; q = ET.SubElement(g, "graph", edgedefault="directed" if directed else "undirected")
    for k, v in N.items(): x = ET.SubElement(q, "node", id=k); [setattr(ET.SubElement(x, "data", key=a), "text", str(v.get(a) or 0)) for a in ("label", "year", "weight", "cluster")]; [setattr(ET.SubElement(x, "data", key=a), "text", v[a]) for a in ("title", "doi") if v.get(a)]
    for a, b, w in E: setattr(ET.SubElement(ET.SubElement(q, "edge", source=a, target=b), "data", key="w"), "text", str(w))
    ET.ElementTree(g).write(f, encoding="utf-8", xml_declaration=True); return f
def pajek(N, E, f, directed=False):
    i = idx(N); io.open(f, "w", encoding="utf-8", newline="\r\n").write("\n".join([f"*Vertices {len(N)}"] + [f'{i[k]} "{v["label"]} {k}"' for k, v in N.items()] + ["*Arcs" if directed else "*Edges"] + [f"{i[a]} {i[b]} {w}" for a, b, w in E]) + "\n"); return f
def nwb(N, E, f, directed=False):
    i = idx(N); s = lambda x: '"' + asc(str(x)).replace('"', "'") + '"'; io.open(f, "w", encoding="utf-8", newline="\n").write("\n".join(["*Nodes " + str(len(N)), "id*int label*string year*int weight*float"] + [f"{i[k]} {s(v['label'] + ' ' + k)} {v['year'] or 0} {v['weight']}" for k, v in N.items()] + ["*DirectedEdges" if directed else "*UndirectedEdges", "source*int target*int weight*float"] + [f"{i[a]} {i[b]} {w}" for a, b, w in E]) + "\n"); return f
def vos(N, E, stem):
    i = idx(N); c = lambda s: str(s).replace("\t", " ").replace("\n", " "); has = all("cluster" in v for v in N.values()); xy = all("x" in v for v in N.values())
    H = ["id", "label", "description", "url"] + ["x", "y"] * xy + ["cluster"] * has + ["weight<Citations>", "score<Pub. year>"]; io.open(stem + "_map.txt", "w", encoding="utf-8").write("\n".join(["\t".join(H)] + ["\t".join(c(z) for z in [i[k], v["label"], v.get("title", v["label"]), "https://doi.org/" + v["doi"] if v.get("doi") else ""] + [v.get("x"), v.get("y")] * xy + [v.get("cluster")] * has + [v["weight"], v["year"]]) for k, v in N.items()]))
    io.open(stem + "_network.txt", "w", encoding="utf-8").write("\n".join(f"{i[a]}\t{i[b]}\t{w}" for a, b, w in E))
    json.dump(dict(network=dict(items=[dict(id=i[k], label=v["label"], description=c(v.get("title", v["label"])), weights={"Citations": v["weight"]}, scores={"Pub. year": v["year"]}, **({"url": "https://doi.org/" + v["doi"]} if v.get("doi") else {}), **({"x": v["x"], "y": v["y"]} if xy else {}), **({"cluster": v["cluster"]} if has else {})) for k, v in N.items()], links=[dict(source_id=i[a], target_id=i[b], strength=w) for a, b, w in E])), io.open(stem + ".json", "w", encoding="utf-8"), ensure_ascii=False); return stem + ".json"
def cyjs(N, E, f): json.dump(dict(elements=dict(nodes=[dict(data=dict(v, id=k, name=v["label"])) for k, v in N.items()], edges=[dict(data=dict(id=f"e{j}", source=a, target=b, weight=w)) for j, (a, b, w) in enumerate(E)])), io.open(f, "w", encoding="utf-8"), ensure_ascii=False); return f
# ---------- 读回：统一返回 {"nodes": [{label, cluster, doi, year, title}], "edges": n}
def read_any(f):
    """按扩展名和内容识别；闭源软件导出的聚类表、地图、清单都从这里进来"""
    raw = open(f, "rb").read(); t = raw.decode("utf-8-sig", "ignore") if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-16"); x = f.lower().rsplit(".", 1)[-1]; O = []; ne = 0
    if x == "json":
        d = json.loads(t); d = d.get("network", d); O = [dict(label=i.get("label", ""), cluster=i.get("cluster"), title=i.get("description", ""), doi=(re.search(r"10\.\d{4,9}/\S+", i.get("url", "")) or [""])[0]) for i in d.get("items", [])]; ne = len(d.get("links", []))
    elif x in ("graphml", "xml", "gexf"):
        r = ET.fromstring(raw); L = lambda e: e.tag.split("}")[-1]; key = {e.get("id"): e.get("attr.name") for e in r.iter() if L(e) == "key"}; att = {e.get("id"): e.get("title") for e in r.iter() if L(e) == "attribute"}
        for e in r.iter():
            if L(e) == "node": d = {key.get(q.get("key"), q.get("key")).lower(): q.text for q in e if L(q) == "data"}; d.update({att.get(q.get("for"), "").lower(): q.get("value") for q in e.iter() if L(q) == "attvalue"}); O.append(dict(label=d.get("label") or e.get("label") or e.get("id"), cluster=d.get("cluster") or d.get("clusterid") or d.get("modularity_class"), title=d.get("title", ""), doi=d.get("doi", ""), year=d.get("year")))
            ne += L(e) == "edge"
    elif x == "net":
        s = "v"
        for l in t.splitlines():
            if l.lower().startswith("*"): s = "v" if l.lower().startswith("*vert") else "e"; continue
            if s == "v" and (m := re.match(r'\s*\d+\s+"([^"]*)"', l)): O.append(dict(label=m[1]))
            ne += s == "e" and bool(l.strip())
    elif x == "ris" or re.search(r"(?m)^TY  - ", t): O = [dict(label=g("TI|T1"), title=g("TI|T1"), doi=g("DO"), year=g("PY|Y1")[:4]) for b in re.split(r"(?m)^ER  -", t)[:-1] for g in [lambda k, b=b: (re.search(rf"(?m)^(?:{k})  - (.+?)\s*$", b) or ["", ""])[1]]]
    elif x == "bib" or t.lstrip().startswith("@"): O = [dict(label=g("title"), title=g("title"), doi=g("doi"), year=g("year")) for b in re.split(r"(?m)^\s*@\w+\s*\{", t)[1:] for g in [lambda k, b=b: re.sub(r"[{}]", "", (re.search(rf"(?i)\b{k}\s*=\s*[{{\"](.+?)[}}\"]\s*,?\s*\n", b + "\n") or ["", ""])[1])]]
    else:
        d = "\t" if t[:2000].count("\t") > t[:2000].count(",") else ","; R = list(csv.DictReader(io.StringIO(t), delimiter=d)); pick = lambda r, *k: next((str(v) for a in k for h, v in r.items() if h and v and re.fullmatch(a, h.strip(), re.I)), "")
        O = [dict(label=pick(r, "label", "title", "node.?name", "references?", "name"), title=pick(r, "title", "document title", "description", "label"), cluster=pick(r, "cluster", "cluster.?id", "clusterid", "group", "partition"), doi=pick(r, "doi") or (re.search(r"10\.\d{4,9}/\S+", pick(r, "url")) or [""])[0], year=pick(r, "year", "publication year", "py")) for r in R]
    return dict(nodes=O, edges=ne)
def keys(O, P):
    """把读回的条目对应到语料：编号、DOI、题名，最后才是库内唯一的“作者＋年份”。逐条返回编号或 None"""
    n = lambda s: re.sub(r"\W+", "", asc(s or "").lower()); D = {p["doi"].lower(): k for k, p in P.items() if p["doi"]}; T = {n(p["title"]): k for k, p in P.items() if len(n(p["title"])) > 15}; A = collections.defaultdict(list); L = []
    [A[n(p["authors"][0].split()[-1]) + str(p["year"])].append(k) for k, p in P.items() if p["authors"]]
    for o in O:
        l = o.get("label") or ""; w = next((x for x in re.findall(r"W\d{4,}", l) if x in P), None); d = ((o.get("doi") or "") or (re.search(r"10\.\d{4,9}/[^\s,;]+", l) or [""])[0]).lower().replace("https://doi.org/", ""); y = re.search(r"\b(1[89]|20)\d\d\b", l); u = A.get(n(re.split(r"[\s,(]", l.strip())[0]) + y[0], []) if y else []
        k = w or D.get(d) or T.get(n(o.get("title"))) or T.get(n(l)) or (u[0] if len(u) == 1 else None)
        L.append(k)
    return L
def match(O, P): return {k: o.get("cluster") for k, o in zip(keys(O, P), O) if k}
