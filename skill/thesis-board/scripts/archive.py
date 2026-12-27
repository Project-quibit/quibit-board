#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
过程文件归档：查引用 → 打包并逐个核对 → 确认后才移走原件。三步分开，任何一步不过都不动原件。
  python archive.py refs  <项目根> <清单.txt> [--also 目录 …]     每个候选还被哪些文件提到；提到的先改链接或移出清单
  python archive.py pack  <项目根> <清单.txt> <包名> [--out _archive]   写 <包名>_清单.tsv，打包，解开逐个比对校验值；不删原件
  python archive.py clear <项目根> <包名> [--out _archive]           包和原件都没变才移走原件；有改动或被占用的留下并列出
清单每行一个相对路径（文件或目录），# 开头为注释。装了 WinRAR 用 RAR，否则用 ZIP。不跟随目录联接。
永不归档的写进 <项目根>/_archive/保留.txt，每行一个相对路径。规则见 references/目录整理.md
"""
import hashlib, io, os, re, shutil, stat, subprocess, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import write_tsv, tsv
TEXT = (".md", ".html", ".htm", ".json", ".py", ".r", ".ps1", ".cmd", ".js", ".canvas", ".tsv", ".txt", ".sh"); SECRET = re.compile(r"token|secret|password|密钥|口令|\.env$|credential", re.I); RAR = next((p for p in (shutil.which("rar"), r"C:\Program Files\WinRAR\Rar.exe") if p and os.path.exists(p)), None)
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
def link(p): s = os.lstat(p); return stat.S_ISLNK(s.st_mode) or bool(getattr(s, "st_file_attributes", 0) & 0x400)
def lines(p): return [x.strip().replace("\\", "/").rstrip("/") for x in io.open(p, encoding="utf-8-sig") if x.strip() and not x.startswith("#")] if os.path.exists(p) else []
def walk(r):
    """不进目录联接；返回文件的绝对路径"""
    for d, D, F in os.walk(r):
        D[:] = [x for x in D if not link(os.path.join(d, x))]
        for f in F: yield os.path.join(d, f)
def expand(root, items):
    """清单 → 文件相对路径；越界、联接、疑似密钥、保留清单命中的一律拒绝"""
    keep = lines(os.path.join(root, "_archive", "保留.txt")); out = []; base = os.path.realpath(root)
    for x in items:
        p = os.path.join(root, x); assert os.path.lexists(p), "清单里有不存在的路径：" + x; assert not link(p), "是目录联接或符号链接，不归档：" + x; assert os.path.realpath(p).startswith(base + os.sep), "超出项目根：" + x
        if os.path.isdir(p): inner = [os.path.join(d, y) for d, D, _ in os.walk(p) for y in D if link(os.path.join(d, y))]; assert not inner, "目录里有联接，先移出清单：" + inner[0]
        for k in keep: assert not (x == k or x.startswith(k + "/") or k.startswith(x + "/")), f"在保留清单里：{x}（{k}）"
        out += [os.path.relpath(f, root).replace("\\", "/") for f in (walk(p) if os.path.isdir(p) else [p])]
    bad = [f for f in out if SECRET.search(os.path.basename(f))]; assert not bad, "像密钥文件，不归档：" + bad[0]
    return sorted(set(out))
def refs(root, items, also=()):
    """候选 → 提到它的文件。目录按相对路径和目录名找，文件按文件名找。候选自己和 _archive 里的不算"""
    K = {x: x.rsplit("/", 1)[-1] for x in items}; hit = {x: [] for x in items}; inside = tuple(os.path.normcase(os.path.abspath(os.path.join(root, x))) for x in items)
    for r in (root, *also):
        for f in walk(r):
            a = os.path.normcase(os.path.abspath(f))
            if not f.lower().endswith(TEXT) or "_archive" in a.split(os.sep) or any(a == i or a.startswith(i + os.sep) for i in inside) or os.path.getsize(f) > 3 * 10**7: continue
            t = io.open(f, encoding="utf-8", errors="ignore").read()
            for x, k in K.items():
                if k in t: hit[x].append(os.path.relpath(f, root).replace("\\", "/"))
    return hit
def pack(root, items, name, out):
    F = expand(root, items); assert F, "清单里没有文件"; o = os.path.join(root, out); os.makedirs(o, exist_ok=True); z = os.path.join(o, name + (".rar" if RAR else ".zip")); assert not os.path.exists(z), "包已存在，换个名字：" + z
    S = [(f, os.path.getsize(os.path.join(root, f)), sha(os.path.join(root, f))) for f in F]; T = tempfile.mkdtemp()
    try:
        if RAR:
            l = os.path.join(T, "l.txt"); io.open(l, "w", encoding="utf-8-sig").write("\n".join(f.replace("/", "\\") for f in F)); r = subprocess.run([RAR, "a", "-m5", "-md1g", "-s", "-rr3p", "-scFl", "-idq", "-r-", z, "@" + l], cwd=root, capture_output=True); assert r.returncode == 0, "打包失败 " + r.stderr.decode("utf-8", "replace")[:300]
        else:
            with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as q: [q.write(os.path.join(root, f), f) for f in F]
        x = os.path.join(T, "x"); os.makedirs(x)
        if RAR: r = subprocess.run([RAR, "x", "-idq", "-y", z, x + os.sep], capture_output=True); assert r.returncode == 0, "解包失败"
        else: zipfile.ZipFile(z).extractall(x)
        bad = [f for f, _, h in S if not os.path.exists(os.path.join(x, f)) or sha(os.path.join(x, f)) != h]; n = sum(1 for _ in walk(x)); assert not bad and n == len(S), f"核对不过：{len(bad)} 个不一致，包内 {n} 个，应为 {len(S)} 个"
    except AssertionError:
        if os.path.exists(z): os.remove(z)
        raise
    finally: shutil.rmtree(T, ignore_errors=True)
    write_tsv(os.path.join(o, name + "_清单.tsv"), ["路径", "字节", "SHA-256"], S); io.open(z + ".sha256", "w", encoding="utf-8").write(f"{sha(z)} *{os.path.basename(z)}\n"); return z, S
def clear(root, name, out):
    o = os.path.join(root, out); z = next((p for p in (os.path.join(o, name + e) for e in (".rar", ".zip")) if os.path.exists(p)), None); assert z, "没有这个包"; assert io.open(z + ".sha256", encoding="utf-8").read().split()[0] == sha(z), "包的校验值变了，不移走原件"
    left, gone, D = [], 0, set()
    for r in tsv(os.path.join(o, name + "_清单.tsv")):
        p = os.path.join(root, r["路径"])
        if not os.path.exists(p): continue
        if sha(p) != r["SHA-256"]: left.append((r["路径"], "打包后改过")); continue
        try: os.remove(p); gone += 1; D.add(os.path.dirname(p))
        except OSError: left.append((r["路径"], "被占用"))
    for d in sorted(D, key=len, reverse=True):
        while os.path.realpath(d) != os.path.realpath(root) and os.path.isdir(d) and not os.listdir(d): os.rmdir(d); d = os.path.dirname(d)
    return gone, left
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 3: sys.exit(__doc__)
    out = a[a.index("--out") + 1] if "--out" in a else "_archive"; root = os.path.abspath(a[1])
    if a[0] == "refs":
        H = refs(root, lines(a[2]), a[a.index("--also") + 1:] if "--also" in a else ()); [print(f"{x}\t{len(h)} 处引用" + "".join("\n    " + y for y in h[:12])) for x, h in H.items()]; print(f"共 {len(H)} 项，{sum(1 for h in H.values() if h)} 项还有引用")
    elif a[0] == "pack": z, S = pack(root, lines(a[2]), a[3], out); print(f"已打包 {len(S)} 个文件，{sum(s[1] for s in S) / 1e6:.1f} MB → {os.path.getsize(z) / 1e6:.1f} MB，解开逐个核对一致。原件未动，确认后运行 clear\n{z}")
    elif a[0] == "clear": n, left = clear(root, a[2], out); print(f"移走 {n} 个原件，留下 {len(left)} 个"); [print("  留下", *x) for x in left]
    else: sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))
