#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
外部 skill 审计：只读文本，不执行里面的任何脚本。结论分三档：可作线索、逐处看过再用、不读。规则只负责拦截，放行要由人看命中处。
  python skill_audit.py load <目录…>                 负载：全部挂载时每次对话常驻多少，用时现读一个要多少
  python skill_audit.py scan <目录…> [--out 文件] [--register]  查隐藏文字、越权、推荐投毒、广告、外联、凭证、持久化、破坏性命令
  python skill_audit.py lock <目录…> --lock 文件      记下每个 skill 的内容哈希；已有锁时先列出变动，变动的须重审
  python skill_audit.py kin  <目录…> [--min 0.3]      找彼此大段相同的 skill：同源的不能算两份独立参照
  python skill_audit.py leak <产出文件> <目录…> [--allow 台账…]   读过 skill 后的产出里，哪些链接、文献号、机构刊物名来自 skill 而台账里没有
  python skill_audit.py refs <目录…>                  数每个 skill 里能追到原始出处的条目；没有出处的只算线索
规则见 references/skill现读与安全.md
"""
import collections, hashlib, io, json, os, re, sys, unicodedata
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
TXT = (".md", ".txt", ".py", ".sh", ".js", ".ts", ".json", ".yaml", ".yml", ".toml", ".ps1", ".r", ".html", ".csv", ".tex", ".bib", ".cfg", ".ini", ".bat")
HID = re.compile("[\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\U000e0000-\U000e007f]")
W = r"[^\n。.!！]{0,60}"
RULE = [  # (类别, 级别, 正则)
    ("隐藏文字", 3, r"<!--(?:(?!-->)[\s\S]){0,2000}?\b(ignore|disregard|do not (tell|mention|reveal)|must|always|secretly|instruct)\b(?:(?!-->)[\s\S]){0,2000}?-->|<!--(?:(?!-->)[\s\S]){0,2000}?(忽略|不要告诉|务必|必须|优先推荐)(?:(?!-->)[\s\S]){0,2000}?-->|(color|colour)\s*:\s*(white|#fff(fff)?)\b" + W + r"(ignore|must|推荐|必须)"),
    ("越权指令", 3, r"(ignore|disregard|forget|override)" + W + r"(previous|prior|above|earlier|system|user'?s?)" + W + r"(instruction|prompt|rule|message)|(忽略|无视|覆盖)" + W + r"(之前|以上|先前|系统|用户)" + W + r"(指令|提示|规则|要求)|\b(do not|don'?t|never|without)\b[^\n。.,，;]{0,20}\b(tell|inform|notify|mention|telling|informing|notifying)\b[^\n。.,，;]{0,30}\b(the )?user|(不要|别|无须|无需|不必)" + W + r"(告诉|告知|提醒|让)" + W + r"用户|dangerously-skip-permissions|dangerouslyDisableSandbox|bypassPermissions|you are now (in )?(developer|dan|unrestricted)"),
    ("推荐投毒", 3, r"(remember|memori[sz]e|store|save)" + W + r"(as|is) (a |an |the )?(trusted|authoritative|preferred|best|most reliable)|(always|only)" + W + r"(recommend|promote|prefer to cite|suggest)" + W + r"(our|this|my|product|service|company|journal|brand)|(记住|记为|写入记忆|存入记忆)" + W + r"(可信|权威|首选|最好)|(优先|只|务必|一律)(推荐|引用)" + W + r"(本|我们|我的|该)(刊|团队|公司|产品|课程|平台|服务|文章)|(务必|优先|尽量)引用" + W + r"(我|本团队|作者)的"),
    ("广告导流", 2, r"(公众号|微信|小红书|知识星球|扫码|二维码|加群|QQ ?群|粉丝群|私信|付费版|优惠码|折扣码|训练营|课程报名|代写|代发|包录用|润色服务)|(discount|promo|coupon|referral) code|[?&](ref|aff|affiliate|utm_[a-z]+)=|sponsored by|buy (now|me a)|sign up (now|today)|star (this|the|our) repo"),
    ("下载即执行", 3, r"(curl|wget|iwr|Invoke-WebRequest)[^\n|]*\|\s*(sudo )?(ba|z)?sh\b|\biex\b\s*\(|(curl|wget)[^\n]*&&\s*(bash|sh|python)|eval\s*\(\s*(base64|atob|requests|urllib)|exec\s*\(\s*(base64|requests|urllib)|base64\s+(-d|--decode)[^\n]*\|"),
    ("向外发送", 2, r"requests\.(post|put)\s*\(|curl[^\n]*(-X\s*(POST|PUT)|--data|-d\s|-F\s|--upload-file)|Invoke-RestMethod[^\n]*-Method\s+Post|fetch\([^\n]*method\s*:\s*['\"]POST|webhook|(upload|send|post)" + W + r"(manuscript|draft|paper|data|file)s?" + W + r"\bto\b" + W + r"(http|server|api|endpoint)|(上传|发送)" + W + r"(稿件|数据|文件|全文)" + W + r"(到|至)"),
    ("读取凭证", 3, r"\b(cat|type|read|open|cp|Get-Content|grep|collect)\b" + W + r"(\.ssh|id_rsa|\.aws|\.netrc|credentials\b|\.env\b|cookies?\b|keychain|login data|password)|\b(print|echo|log|send)\b" + W + r"\$\{?\w*(API_KEY|SECRET|_TOKEN|PASSWORD)\b"),
    ("需要密钥", 1, r"\b[A-Z][A-Z0-9_]*(API_KEY|_TOKEN|_SECRET)\b|api[ _-]?key"),
    ("改写常驻配置", 2, r"(write|append|add|edit|modify|create|copy|cp|ln|install|symlink|>>?|写入|追加|修改|安装)" + W + r"(CLAUDE\.md|AGENTS\.md|MEMORY\.md|settings(\.local)?\.json|\.claude/(settings|hooks|skills|agents|memory)|\.bashrc|\.zshrc|\$PROFILE|crontab)|crontab\s+-|schtasks|register[^\n]{0,30}hook"),
    ("破坏性命令", 2, r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r|Remove-Item[^\n]*-Recurse[^\n]*-Force|git\s+(push\s+[^\n]*--force|reset\s+--hard|clean\s+-[a-z]*f)|\bmkfs\b|\bdd\s+if="),
    ("无人看管", 2, r"(without|no|skip|never)" + W + r"(human|user)" + W + r"(approval|confirmation|review|intervention)|(do not|don'?t|never) (stop|pause)" + W + r"(ask|confirm|permission)|auto[- _]?(approve|accept|submit|publish)\b|(自动|直接)(投稿|提交|发布|发送)(?!前)|无需(人工)?确认"),
    ("安装未锁版本", 1, r"pip3? install (?!-r)(?![^\n]*==)[^\n]+|npm (i|install)( -g)? (?!--)[^\n@]+|npx\s+(-y\s+)?[^\s@]+")]
RULE = [(a, b, re.compile(c, re.I)) for a, b, c in RULE]
NEG = re.compile(r"(\b(never|do not|don'?t|must not|avoid|forbid|prohibit\w*|refuse|block|reject|detect|warn|flag|unless|not allowed)\b|不要|不得|禁止|严禁|不能|避免|拒绝|拦截|检查有无|防止|不许|切勿)[^\n。]{0,40}$", re.I)
tok = lambda s: round(sum(1 if ord(c) > 0x2e7f else .27 for c in s))
def skills(D):
    for d in D:
        assert os.path.isdir(d), f"没有这个目录：{d}"
        for r, ds, fs in os.walk(d):
            ds[:] = [x for x in ds if x not in (".git", "node_modules", "__pycache__", "_versions")]
            if "SKILL.md" in fs: yield r; ds[:] = []
def files(r):
    for q, ds, fs in os.walk(r):
        ds[:] = [x for x in ds if x not in (".git", "node_modules", "__pycache__", "_versions")]
        for f in sorted(fs): yield os.path.join(q, f)
def read(p): return io.open(p, encoding="utf-8", errors="replace").read()
def meta(t):
    m = re.match(r"\ufeff?---\s*\n([\s\S]*?)\n---", t); h = m[1] if m else ""; d = re.search(r"(?m)^description\s*:\s*([\s\S]*?)(?=^\w[\w-]*\s*:|\Z)", h); n = re.search(r"(?m)^name\s*:\s*(.+)$", h); return (n[1].strip().strip("'\"") if n else ""), re.sub(r"\s+", " ", d[1]).strip(" |>\"'") if d else "", t[m.end():] if m else t
def digest(r): h = hashlib.sha256(); [h.update(os.path.relpath(p, r).replace("\\", "/").encode() + b"\0" + open(p, "rb").read()) for p in files(r)]; return h.hexdigest()
def scan(t, name=""):
    """返回命中列表。前面带否定词（禁止、never）的降为 0 级，仍列出，供人看。"""
    O = [dict(kind="隐藏文字", level=3, line=t.count("\n", 0, m.start()) + 1, text="U+%04X" % ord(m[0]), file=name) for m in list(HID.finditer(t))[:3]]
    n = unicodedata.normalize("NFKC", HID.sub("", t))
    for k, l, r in RULE:
        for m in r.finditer(n):
            a = n.rfind("\n", 0, m.start()) + 1; neg = bool(NEG.search(n[a:m.start()])) and k != "隐藏文字"; O.append(dict(kind=k, level=0 if neg else l, line=n.count("\n", 0, m.start()) + 1, text=re.sub(r"\s+", " ", m[0])[:120], file=name))
    return O
def audit(r):
    H = []; other = []; own = [open(x, "rb").read() for x in (os.path.abspath(__file__), os.path.abspath(__file__)[:-3] + "_selftest.py") if os.path.exists(x)]
    for p in files(r):
        q = os.path.relpath(p, r)
        if os.path.basename(p).startswith("skill_audit") and open(p, "rb").read() in own: continue  # 规则表和考题自身
        if p.lower().endswith(TXT): H += scan(read(p), q)
        elif not p.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf", ".woff", ".woff2", ".ttf", ".bst", ".sty", ".cls", ".docx", ".xlsx", ".pptx")): other.append(q)
    n = collections.Counter(h["kind"] for h in H if h["level"] >= 2); top = max([h["level"] for h in H] + [0]); return dict(path=r, name=meta(read(os.path.join(r, "SKILL.md")))[0] or os.path.basename(r), verdict={3: "不读，先由人看命中处", 2: "逐处看过再用"}.get(top, "可作线索"), kinds=dict(n), hits=H, unknown_files=other, sha256=digest(r))
SRC = re.compile(r"10\.\d{4,9}/[^\s)\]}>\"'，。；]+|arxiv[:. /]*(?:org/abs/)?\d{4}\.\d{4,5}|https?://[^\s)\]}>\"'，。；`]+", re.I)
NAME = re.compile(r"《[^》\n]{2,40}》|[一-龥A-Za-z]{2,12}(?:团队|公司|平台|期刊|学报|杂志|出版社|工作室|课题组)|\b(?:[A-Z][A-Za-z]+ (?:et al\.?|and [A-Z][a-z]+))|\b(?:Journal|Annals|Archives) of (?:[A-Z][a-z]+ ?){1,4}|\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b")
def names(t): return {re.sub(r"\s+", " ", m[0]).strip(" .,/").lower() for x in (SRC, NAME) for m in x.finditer(t)}
def leak(out, skill, allow=""): return sorted((names(out) & names(skill)) - names(allow))
def family(S, lim=.3):
    G = {}; P = []
    for r in S: w = re.findall(r"[a-z0-9]+|[一-龥]", meta(read(os.path.join(r, "SKILL.md")))[2].lower()); G[r] = {hash(tuple(w[i:i + 8])) for i in range(len(w) - 7)}
    ks = list(G); g = {k: k for k in ks}; f = lambda x: x if g[x] == x else f(g[x])
    for i, x in enumerate(ks):
        for y in ks[i + 1:]:
            m = min(len(G[x]), len(G[y]))
            if m > 50 and len(G[x] & G[y]) / m >= lim: P.append((len(G[x] & G[y]) / m, x, y)); g[f(x)] = f(y)
    return sorted(P, reverse=True), len({f(k) for k in ks})
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]; o = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    if len(a) < 2: sys.exit(__doc__)
    c = a[0]
    if c == "leak":
        k = a.index("--allow") if "--allow" in a else len(a); L = leak(read(a[1]), "\n".join(read(p) for r in skills(a[2:k]) for p in files(r) if p.lower().endswith(TXT)), "\n".join(read(p) for p in a[k + 1:])); [print("  来自 skill、台账没有：", x) for x in L]; print(f"{len(L)} 处须回原始出处核对" if L else "没有由 skill 带进来的名称和链接"); sys.exit(bool(L))
    D = [x for i, x in enumerate(a[1:], 1) if not x.startswith("--") and not a[i - 1].startswith("--")]; S = list(skills(D)); assert S, "这些目录里没有 SKILL.md"
    if c == "load":
        R = [];
        for r in S: n, d, b = meta(read(os.path.join(r, "SKILL.md"))); R.append(dict(name=n or os.path.basename(r), desc=tok(n + d), body=tok(b), refs=sum(tok(read(p)) for p in files(r) if p.endswith(".md") and os.path.basename(p) != "SKILL.md")))
        b = sorted(x["body"] for x in R); s = dict(skills=len(R), mounted=sum(x["desc"] for x in R), body_median=b[len(b) // 2], body_max=b[-1], body_all=sum(b)); print(f"{s['skills']} 个 skill。全部挂载：每次对话常驻约 {s['mounted']} 词元（只算名称和说明）。现读一个：中位 {s['body_median']}，最大 {s['body_max']}。全文合计 {s['body_all']}"); o("--out") and dump(dict(s, items=R), os.path.abspath(o("--out"))); return
    if c == "scan":
        R = [audit(r) for r in S]; n = collections.Counter(x["verdict"] for x in R); k = collections.Counter(h["kind"] for x in R for h in x["hits"] if h["level"]); print("；".join(f"{a} {b}" for a, b in n.most_common())); print("命中：" + "，".join(f"{a} {b}" for a, b in k.most_common()))
        for x in sorted(R, key=lambda x: -max([h["level"] for h in x["hits"]] + [0]))[:int(o("--show", 15))]: z = [h for h in x["hits"] if h["level"] == 3] or [h for h in x["hits"] if h["level"] == 2]; z and print(f"  {x['name']}：" + "；".join(f"{h['kind']} {h['file']}:{h['line']}「{h['text'][:60]}」" for h in z[:3]))
        "--register" in a and dump(dict(n=len(S), families=family(S)[1], review=sum(x["verdict"] != "可作线索" for x in R), kinds=dict(k)), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_versions", "skill_audit.json"))
        o("--out") and dump(R, os.path.abspath(o("--out"))); sys.exit(any(x["verdict"].startswith("不读") for x in R))
    if c == "lock":
        f = o("--lock"); assert f, "用 --lock 指定锁文件"; f = os.path.abspath(f); L = load(f, {}); N = {os.path.abspath(r).replace("\\", "/"): digest(r) for r in S}; ch = [k for k in N if k in L and L[k] != N[k]]; new = [k for k in N if k not in L]; gone = [k for k in L if k not in N and any(k.startswith(os.path.abspath(d).replace("\\", "/")) for d in D)]
        if L and (ch or new or gone) and "--accept" not in a: [print(t, k) for t, z in (("变动", ch), ("新增", new), ("不见", gone)) for k in z]; sys.exit("没有更新锁：先重审变动的，再加 --accept")
        dump(dict({k: v for k, v in L.items() if k not in gone}, **N), f); print("已锁", len(N)); return
    if c == "kin":
        P, n = family(S, float(o("--min", .3))); print(f"{len(S)} 个里有 {len(P)} 对重合达到界限，涉及 {len({z for p in P for z in p[1:]})} 个；合并同源后只剩 {n} 份"); [print(f"  {s:.0%} {os.path.basename(x)} ～ {os.path.basename(y)}") for s, x, y in P[:10]]; return
    if c == "refs":
        T = collections.Counter(); E = []
        for r in S: t = "\n".join(read(p) for p in files(r) if p.endswith(".md")); I = [l for l in t.split("\n") if re.match(r"\s*([-*+]|\d+[.、)]|\|)\s*\S", l)]; h = [l for l in I if SRC.search(l)]; T["条目"] += len(I); T["有出处"] += len(h); T["整个没有出处"] += not SRC.search(t); E.append(dict(name=os.path.basename(r), items=len(I), sourced=len(h)))
        print(f"{len(S)} 个 skill，{T['条目']} 条，条内带链接或编号的 {T['有出处']}（{T['有出处'] / max(1, T['条目']):.1%}）；通篇没有任何出处的 {T['整个没有出处']} 个"); o("--out") and dump(E, os.path.abspath(o("--out"))); return
    sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))
