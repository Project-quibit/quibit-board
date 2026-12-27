#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""archive.py 与 manuscript.py 的自测。单独运行，不在 evolve.py 的考题名单里。"""
import io, os, shutil, subprocess, sys, tempfile, zipfile
sys.stdout.reconfigure(encoding="utf-8"); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import archive as A, manuscript as M
E = []; T = tempfile.mkdtemp(); R = os.path.join(T, "项目"); w = lambda p, s: (os.makedirs(os.path.dirname(os.path.join(R, p)), exist_ok=True), io.open(os.path.join(R, p), "w", encoding="utf-8").write(s)); ex = lambda p: os.path.exists(os.path.join(R, p))
def no(f, *a):
    try: f(*a); return False
    except AssertionError: return True
try:
    w("旧稿/一.md", "甲"); w("旧稿/子/二 空格.txt", "乙" * 5000); w("旧稿/三.md", "丙"); w("说明.md", "见 旧稿/一.md"); w("API token.txt", "x"); w("保留/库.db", "z"); w("_archive/保留.txt", "保留\n"); w("现稿.md", "")
    H = A.refs(R, ["旧稿/一.md", "旧稿/三.md"]); E += [("有引用的要列出", H["旧稿/一.md"] == ["说明.md"]), ("没引用的为空", H["旧稿/三.md"] == [])]
    E += [("密钥拒收", no(A.expand, R, ["API token.txt"])), ("保留清单拒收", no(A.expand, R, ["保留/库.db"])), ("越界拒收", no(A.expand, R, ["../x"])), ("不存在拒收", no(A.expand, R, ["没有"]))]
    if os.name == "nt":
        os.makedirs(os.path.join(T, "外部")); io.open(os.path.join(T, "外部", "原始.txt"), "w").write("1"); subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(R, "旧稿2"), os.path.join(T, "外部")], capture_output=True); E += [("目录联接拒收", ex("旧稿2") and no(A.expand, R, ["旧稿2"]))]; w("套/a.md", "1"); subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(R, "套", "联"), os.path.join(T, "外部")], capture_output=True); E += [("目录里有联接也拒收", no(A.expand, R, ["套"]))]
    z, S = A.pack(R, ["旧稿"], "包", "_archive"); E += [("三个文件都进包", len(S) == 3), ("打包不删原件", ex("旧稿/一.md")), ("重名不覆盖", no(A.pack, R, ["旧稿"], "包", "_archive"))]
    w("旧稿/三.md", "改过"); n, left = A.clear(R, "包", "_archive"); E += [("没变的移走", n == 2 and not ex("旧稿/一.md")), ("空目录清掉", not ex("旧稿/子")), ("改过的留下", ex("旧稿/三.md") and left == [("旧稿/三.md", "打包后改过")]), ("别的文件不动", ex("说明.md") and ex("保留/库.db")), ("联接指向的原件还在", os.name != "nt" or os.path.exists(os.path.join(T, "外部", "原始.txt")))]
    w("四.md", "1"); z, _ = A.pack(R, ["四.md"], "包2", "_archive"); open(z, "ab").write(b"0"); E += [("包坏了不移走", no(A.clear, R, "包2", "_archive") and ex("四.md"))]
    N = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'; p = lambda s: f"<w:p><w:r><w:t>{s}</w:t></w:r></w:p>"
    def doc(f, P, tab="甲", foot="脚"):
        with zipfile.ZipFile(f, "w") as q: q.writestr("word/document.xml", f'<w:document {N}><w:body>' + "".join(map(p, P)) + f"<w:tbl><w:tr><w:tc>{p(tab)}</w:tc></w:tr></w:tbl></w:body></w:document>"); q.writestr("word/footer1.xml", f"<w:ftr {N}>{p(foot)}</w:ftr>")
        return f
    P = ["题名", "Keywords: a; b", "引言共六字", "1 对象和方法", "用myopia量表", "2 结  果", "有12.5%的人[1-3]", "表1 不计", "注：不计", "3 讨  论", "好", "参考文献", "[1] 不计"]
    a, b, c, d = (doc(os.path.join(T, x + ".docx"), *y) for x, y in (("a", (P,)), ("b", (P,)), ("c", ([x for x in P if x != "好"], "甲", "脚")), ("d", (P, "乙", "手填"))))
    n, s = M.count(a); E += [("字数口径", s == {"引言": 5, "1 对象和方法": 6 + 4, "2 结果": 3 + 4, "3 讨论": 3 + 1} or (n, s)), ("标题内空格不并节", "2 结果" in s and "3 讨论" in s)]
    E += [("相同无手改", M.edits(a, b) == []), ("删段查得出", M.edits(a, c) == [("正文", "好", "")]), ("表和页脚查得出", {x[0] for x in M.edits(a, d)} == {"表1", "页眉页脚"}), ("同版通过", M.same(a, b)[0] == []), ("表不同要报", M.same(a, d)[0] == ["表格"])]
    Q = ["题名", "摘要：升至0.7，降至0.6", "Keywords: a", "引言用R 4.5", "1 对象和方法", "1.1 资料 仅供参考", "2 结果", "增加0.129，95%置信区间", "3 讨论", "3.1 局限性 甲", "仅供参考", "3.2 结语", "好", "参考文献", "[1] R 4.5"]; g = doc(os.path.join(T, "g.docx"), Q); t = os.path.join(T, "约定.tsv"); H = "编号\t约定\t正则\t范围\t允许次数\n"; put = lambda x: io.open(t, "w", encoding="utf-8").write(H + x); D = M.scopes(g)
    E += [("局限性只到下一小节", D["局限性"] == ["3.1 局限性 甲", "仅供参考"]), ("文献不算正文", all("[1]" not in x for x in D["全文"]))]
    put("版\tx\tR \\d\t正文\t0\n增\tx\t增加\\d\t结果\t0\n摘\tx\t\\d\\.\\d\t摘要\t2\n限\tx\t仅供参考\t局限性以外\t0\n"); E += [("违反的查得出，允许次数内放行", [(x[0], x[2]) for x in M.rules(t, g)] == [("版", 1), ("增", 1), ("限", 1)])]
    put("错\tx\ty\t没这个范围\t0\n"); E += [("范围写错拒收", no(M.rules, t, g))]; put(""); E += [("空表拒收", no(M.rules, t, g))]
finally:
    for j in ("旧稿2", os.path.join("套", "联")):
        if os.path.lexists(os.path.join(R, j)): os.rmdir(os.path.join(R, j))
    shutil.rmtree(T, ignore_errors=True)
bad = [(n, r) for n, r in E if r is not True]; print(f"通过 {len(E) - len(bad)}/{len(E)}"); [print("失败", *x) for x in bad]; sys.exit(bool(bad))
