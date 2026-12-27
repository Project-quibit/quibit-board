#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
自迭代：表述和工具都按“现任对候选”比，候选不能更差、且至少一项更好才替换。提出候选的人不能同时改考题。
  python evolve.py text <旧.md> <新.md> [--out 目标]     比较两版文字；通过且给了 --out 才写出
  python evolve.py tool <脚本名> <候选.py> [--bench "命令"] [--why 理由]   在副本里跑全部自测和基准，通过才替换，旧版存 _versions/
  python evolve.py back <脚本名>                        退回上一版
  python evolve.py log                                迭代记录
基准命令里用 {skill} 代表副本目录，最后一行须输出一个数，越大越好。规则见 references/自我纠偏.md
"""
import collections, datetime, hashlib, io, json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
H = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(H); V = os.path.join(ROOT, "_versions"); LOG = os.path.join(V, "log.json"); EXAM = ("loop_selftest.py", "suite_selftest.py", "review_selftest.py", "skill_audit_selftest.py", "refs_selftest.py", "multilang_selftest.py", "follow_selftest.py"); stamp = lambda: datetime.datetime.now().strftime("%Y%m%d_%H%M%S"); sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
STRONG = "导致|造成|证明了|证实了|排除了|完全一致|毫无疑问|必然|首次|填补.{0,4}空白|显著优于"; HEDGE = "可能|提示|未见|不能确定|不能排除|尚不|未定|证据不足|局限|仅|不能"; PAD = "值得注意的是|需要指出的是|众所周知|综上所述|不难看出|在一定程度上|具有重要意义|进行了|对于.{1,12}而言|与此同时"
def feats(t):
    B = re.sub(r"\[@[^\]]+\]", "", t); s = [x for x in re.split(r"[。！？\n]", B) if len(x.strip()) > 3]; L = [len(x.strip()) for x in s]
    return dict(numbers=collections.Counter(re.findall(r"(?<![A-Za-z])\d+(?:\.\d+)?%?", B)), cites=collections.Counter(re.findall(r"\[@[^\]]+\]", t)), strong=len(re.findall(STRONG, B)), hedge=len(re.findall(HEDGE, B)), pad=len(re.findall(PAD, B)), ask=len(re.findall(r"[？?]", B)), long=sum(x > 80 for x in L), mean=sum(L) / max(1, len(L)), chars=len(re.sub(r"\s", "", B)), dash=len(re.findall("——", B)))
def text(a, b):
    """返回 (是否通过, 问题, 改善)。硬门槛：数字、引文不变，断言不加强，限定语不减少。"""
    A, B = feats(a), feats(b); bad = []; good = []
    for k, n in (("numbers", "数字"), ("cites", "引文")):
        lost, new = A[k] - B[k], B[k] - A[k]; bad += [f"{n}少了 {dict(lost)}"] if lost else []; bad += [f"{n}多了 {dict(new)}"] if new else []
    if B["strong"] > A["strong"]: bad.append(f"强断言由 {A['strong']} 处增为 {B['strong']} 处")
    if B["hedge"] < A["hedge"]: bad.append(f"限定语由 {A['hedge']} 处减为 {B['hedge']} 处，逐处确认结论没有变强")
    for k, n in (("pad", "套话"), ("ask", "问句"), ("long", "超过 80 字的句子"), ("dash", "破折号")): (good if B[k] < A[k] else bad if B[k] > A[k] else []).append(f"{n} {A[k]}→{B[k]}")
    if B["mean"] < A["mean"] * .97: good.append(f"平均句长 {A['mean']:.0f}→{B['mean']:.0f}")
    if B["chars"] < A["chars"] * .97: good.append(f"字数 {A['chars']}→{B['chars']}")
    return not bad and bool(good), bad, good
def exam(d, bench):
    """在目录 d 里考试，返回 (全过, 通过题数, 基准分)"""
    P = [subprocess.Popen([sys.executable, os.path.join(d, "scripts", x)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONIOENCODING="utf-8", EVOLVE_CHILD="1")) for x in EXAM if os.path.exists(os.path.join(d, "scripts", x))]; O = [(p.communicate()[0].decode("utf-8", "replace"), p.returncode) for p in P]; n = sum(int(m) for o, _ in O for m in re.findall(r"通过 (\d+)/\d+", o)); s = None
    if bench: r = subprocess.run(bench.replace("{skill}", d), shell=True, capture_output=True); q = re.findall(r"-?\d+\.?\d*", r.stdout.decode("utf-8", "replace").strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else []; s = float(q[-1]) if q else float("-inf")
    return all(c == 0 for _, c in O), n, s, "\n".join(l for o, _ in O for l in o.splitlines() if l.startswith("失败") or "Error" in l)
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]; o = lambda k: a[a.index(k) + 1] if k in a else None
    if not a: sys.exit(__doc__)
    L = load(LOG, [])
    if a[0] == "text":
        r = lambda p: io.open(p, encoding="utf-8").read(); ok, bad, good = text(r(a[1]), r(a[2])); print("通过" if ok else "不通过"); [print("  问题：", x) for x in bad]; [print("  改善：", x) for x in good]
        if ok and o("--out"): io.open(o("--out"), "w", encoding="utf-8", newline="\n").write(r(a[2])); print("已写出", o("--out"))
        L.append(dict(at=stamp(), kind="表述", name=os.path.basename(a[1]), ok=ok, bad=bad, good=good)); dump(L, LOG); sys.exit(not ok)
    if a[0] == "tool":
        n, new, bench = a[1], os.path.abspath(a[2]), o("--bench"); assert n not in EXAM, "考题不能走自迭代；改考题要由人决定"; cur = os.path.join(H, n); assert os.path.exists(cur), "没有这个脚本"; assert sha(cur) != sha(new), "候选与现任相同"; T = [os.path.join(tempfile.mkdtemp(), "skill") for _ in "ab"]
        for d in T: shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns("_versions", "__pycache__", "tools"))
        shutil.copy(new, os.path.join(T[1], "scripts", n)); (a0, n0, s0, _), (a1, n1, s1, w) = (exam(d, bench) for d in T); ok = a1 and n1 >= n0 and (not bench or s1 >= s0); better = ok and ((bench and s1 > s0) or (not a0) or bool(o("--why"))); print(f"现任：自测 {n0}，基准 {s0}\n候选：自测 {n1}，基准 {s1}"); print(w) if w else None
        if better: z = f"{stamp()}_{n}"; os.makedirs(V, exist_ok=True); shutil.copy(cur, os.path.join(V, z)); shutil.copy(new, cur); print("已替换，旧版在 _versions/" + z)
        else: print("不替换：" + ("自测或基准变差" if not ok else "没有更好的证据；修缺陷或加功能须写 --why"))
        L.append(dict(at=stamp(), kind="工具", name=n, ok=bool(better), old=[n0, s0], new=[n1, s1], why=o("--why") or "")); dump(L, LOG); sys.exit(not better)
    if a[0] == "back": X = sorted(x for x in os.listdir(V) if x.endswith("_" + a[1])); assert X, "没有旧版"; shutil.move(os.path.join(V, X[-1]), os.path.join(H, a[1])); L.append(dict(at=stamp(), kind="退回", name=a[1], ok=True)); dump(L, LOG); print("已退回", X[-1])
    if a[0] == "log": [print(x["at"], x["kind"], x["name"], "采用" if x["ok"] else "未采用", x.get("why", "")) for x in L]
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))
