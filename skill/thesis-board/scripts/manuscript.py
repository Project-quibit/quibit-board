#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
稿件与投稿文件夹：数字数、找手改、核对两份是否同一版。只读，不改 Word。
  python manuscript.py count <稿.docx> …                 引言至结论，中文按字、英文和数字按词；不计图表、摘要、声明、文献
  python manuscript.py edits <重建的旧版.docx> <投稿文件夹现版.docx>   用户在现版上改了什么（正文、表、页眉页脚、批注、修订、高亮）
  python manuscript.py same  <源稿.docx> <投稿稿.docx>       引文域、表格、图数、文献条数是否一致；不一致返回非零
  python manuscript.py rules <约定.tsv> <稿.docx> …          逐条查用户定过的写作约定有没有被后来的改稿带坏；超出允许次数返回非零
约定表五列：编号、约定、正则、范围（全文、正文、中文正文、摘要、方法、结果、讨论、局限性、局限性以外）、允许次数。样例在 assets/稿件约定_示例.tsv。
edits 不比段落格式：Word 保存时会去掉与样式相同的设置，逐项比会误报。版式请导出 PDF 后比渲染。
"""
import difflib, re, sys, zipfile
import xml.etree.ElementTree as E
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
def ptext(p): return "".join((x.text or "") if x.tag == W + "t" else "\t" if x.tag == W + "tab" else "" for x in p.iter() if x.tag in (W + "t", W + "tab"))
def body(z): return E.fromstring(z.read("word/document.xml")).find(W + "body")
def paras(b): return [ptext(c).strip() for c in b if c.tag == W + "p"]
def tables(b): return [[ptext(c).strip() for c in t.iter(W + "tc")] for t in b.iter(W + "tbl")]
def count(f):
    P = paras(body(zipfile.ZipFile(f))); a = next((i for i, t in enumerate(P) if re.match(r"(Keywords|Key words)", t, re.I)), None); a = next((i for i, t in enumerate(P) if t.startswith(("关键词", "【关键词】"))), -1) if a is None else a
    b = next((i for i, t in enumerate(P) if re.sub(r"\s", "", t) in ("参考文献", "[参考文献]")), None); assert b is not None, "没有“参考文献”标题，找不到正文结尾"; n = {}; sec = "引言"
    for t in P[a + 1:b]:
        h = re.match(r"(\d)[\s\u3000]+(\S[\s\S]{0,15})$", t); k = re.sub(r"\s", "", h[2]) if h else ""
        if h and not re.search(r"[。；，]", k): sec = h[1] + " " + k          # 标题内的空格（“结  果”）不影响分节
        if not t or re.match(r"((表|图)\s*\d|(Tab|Fig)\.|注：|数据可[得用]性)", t): continue
        t = re.sub(r"\[\d+(?:[,\-–]\d+)*\]", "", t); n[sec] = n.get(sec, 0) + len(re.findall(r"[\u3400-\u9fff]", t)) + len(re.findall(r"[A-Za-z][A-Za-z\-]*\d*|\d+(?:[.,\u2009\u00a0 ]\d+)*%?", t))
    return sum(n.values()), n
def edits(a, b):
    A, B = zipfile.ZipFile(a), zipfile.ZipFile(b); x, y = body(A), body(B); out = []
    def cmp(where, p, q):
        for t, i, i2, j, j2 in difflib.SequenceMatcher(None, p, q, autojunk=False).get_opcodes():
            if t != "equal": out.append((where, " / ".join(p[i:i2]), " / ".join(q[j:j2])))
    cmp("正文", paras(x), paras(y)); S, U = tables(x), tables(y)
    if len(S) != len(U): out.append(("表格数", str(len(S)), str(len(U))))
    for i, (s, u) in enumerate(zip(S, U), 1): cmp(f"表{i}", s, u)
    hf = lambda z: sorted(t for n in z.namelist() if re.match(r"word/(header|footer)\d*\.xml", n) for t in [" ".join(ptext(p) for p in E.fromstring(z.read(n)).iter(W + "p")).strip()] if t); cmp("页眉页脚", hf(A), hf(B))
    for n, tag in (("插入修订", "ins"), ("删除修订", "del"), ("高亮", "highlight")):
        c, d = (sum(1 for _ in r.iter(W + tag)) for r in (x, y))
        if c != d: out.append((n, str(c), str(d)))
    c, d = (sum(1 for _ in E.fromstring(z.read("word/comments.xml")).iter(W + "comment")) if "word/comments.xml" in z.namelist() else 0 for z in (A, B))
    if c != d: out.append(("批注", str(c), str(d)))
    return out
def facts(f):
    z = zipfile.ZipFile(f); b = body(z); x = "".join(t.text or "" for t in b.iter(W + "instrText")); P = paras(b); i = next((i for i, t in enumerate(P) if re.sub(r"\s", "", t) == "参考文献"), len(P)); refs = sum(1 for t in P[i + 1:] if re.match(r"\[\d+\]", t))
    return {"引文域": (len(re.findall("ZOTERO_ITEM", x)), sorted(re.findall(r'"citationID":"([^"]+)"', x))), "表格": tables(b), "图数": sum(1 for _ in b.iter("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline")) + sum(1 for _ in b.iter("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}anchor")), "文献条数": refs}
def same(a, b): A, B = facts(a), facts(b); return [k for k in A if A[k] != B[k]], A, B
def scopes(f):
    """按用途切出各部分的段落；正文指引言至结论，含表格"""
    b = body(zipfile.ZipFile(f)); P = [ptext(p).strip() for p in b.iter(W + "p")]; k = lambda t: re.sub(r"\s", "", t); end = next((i for i, t in enumerate(P) if k(t) in ("参考文献", "[参考文献]")), None); assert end is not None, "没有“参考文献”标题，找不到正文结尾"
    kw = max([i for i, t in enumerate(P[:end]) if re.match(r"(Keywords|Key words|关键词|【关键词】)", t, re.I)] or [-1]); D = {"全文": P[:end], "正文": P[kw + 1:end], "摘要": [t for t in P[:kw + 1] if re.match(r"(摘\s*要|【摘要】)", t)], "方法": [], "结果": [], "讨论": [], "局限性": []}; sec = ""; lim = False
    for t in D["正文"]:
        h = re.match(r"\d[\s\u3000]+(\S[\s\S]{0,15})$", t); n = k(h[1]) if h else ""
        if h and not re.search(r"[。；，]", n): sec = next((s for s in ("方法", "结果", "讨论") if s in n), ""); lim = False
        m = re.match(r"\d\.\d+[\s\u3000]*(.{0,14})", t)
        if m: lim = "局限" in m[1]
        if sec: D[sec].append(t)
        if lim: D["局限性"].append(t)
    D["中文正文"] = [t for t in D["正文"] if re.search(r"[\u3400-\u9fff]", t)]; D["局限性以外"] = [t for t in D["中文正文"] if t not in D["局限性"]]; return D
def rules(tsv, f):
    """返回 [(编号, 约定, 次数, 允许, 例句)]，只列超出的"""
    D = scopes(f); out = []; L = [l.rstrip("\r\n").split("\t") for l in open(tsv, encoding="utf-8-sig") if l.strip()][1:]; assert L, "约定表是空的"
    for r in L:
        assert len(r) == 5 and r[3] in D, f"约定表这一行不对：{r}"; H = [(m, t) for t in D[r[3]] for m in re.finditer(r[2], t)]
        if len(H) > int(r[4]): out.append((r[0], r[1], len(H), int(r[4]), [t[max(0, m.start() - 15):m.end() + 15] for m, t in H[:3]]))
    return out
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2 or (a[0] in ("edits", "same") and len(a) != 3): sys.exit(__doc__)
    if a[0] == "rules":
        assert len(a) > 2, "要给约定表和稿件"; n = 0
        for f in a[2:]:
            R = rules(a[1], f); n += len(R); print(re.split(r"[\\/]", f)[-1], f"违反 {len(R)} 条" if R else "约定都守住了"); [print(f"  [{i}] {w}：{c} 处，允许 {m} 处\n     " + "\n     ".join(x)) for i, w, c, m, x in R]
        sys.exit(bool(n))
    if a[0] == "count":
        for f in a[1:]: n, d = count(f); print(re.split(r"[\\/]", f)[-1], n, d)
    elif a[0] == "edits":
        R = edits(a[1], a[2]); print(f"现版有 {len(R)} 处不同于重建版" if R else "没有发现手改"); [print(f"[{w}] {p[:300] or '（无）'}\n   → {q[:300] or '（删去）'}") for w, p, q in R]
    elif a[0] == "same":
        bad, A, B = same(a[1], a[2]); print("引文域 %d/%d，图 %d/%d，表 %d/%d，文献 %d/%d" % (A["引文域"][0], B["引文域"][0], A["图数"], B["图数"], len(A["表格"]), len(B["表格"]), A["文献条数"], B["文献条数"])); print("不一致：" + "、".join(bad) if bad else "一致"); sys.exit(bool(bad))
    else: sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))
