"""文件索引（PBS-32）：源码里的引用、手册的条目标题和条目编号引用。只看文本，不执行代码。"""

import posixpath
import re

MAX_BYTES = 512 * 1024
MAX_REFS = 200
MAX_HEADS = 400
EXTS = (".py", ".nut", ".das", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".lua", ".blk", ".md", ".h", ".hpp",
        ".c", ".cpp", ".cs", ".go", ".rs", ".json", ".css", ".tpl", ".sh", ".ps1")
INDEX_FILES = ("__init__.py", "index.js", "index.ts", "mod.rs", "init.lua")

_CODE = [
    re.compile(r"^\s*from\s+(\.*[\w.]*)\s+import\b", re.M),                 # python
    re.compile(r"^\s*import\s+([\w.]+(?:\s*,\s*[\w.]+)*)", re.M),
    re.compile(r"""\brequire(?:Optional|_optional)?\s*\(\s*["']([^"'\n]{1,200})["']"""),   # js / squirrel / lua
    re.compile(r"""\brequire\s+["']([^"'\n]{1,200})["']"""),               # das / lua
    re.compile(r"""\bimport\s+(?:[\w*{}\s,]+\s+from\s+)?["']([^"'\n]{1,200})["']"""),       # es module
    re.compile(r"""^\s*#\s*include\s+["<]([^">\n]{1,200})[">]""", re.M),   # c / blk
    re.compile(r"""\b(?:dofile|loadfile|include|load|import_script)\s*\(\s*["']([^"'\n]{1,200})["']"""),
    re.compile(r"""^\s*(?:require|options)\s+([\w/.]+)\s*$""", re.M),     # das 的 require a/b
]
_MD_LINK = re.compile(r"\]\(\s*<?([^)\s>#?]{1,200})")
_HEAD = re.compile(r"^(#{1,4})\s+(.{1,160}?)\s*#*\s*$", re.M)
# ----2026-12-19 02:50 条目识别太松：文档标题、代码块里的 # 行、没编号的小节都算成条目 PBE-30s
INDEX_VER = 2                      # 识别规则变了就加一，服务器会按新规则重建索引
_EID = re.compile(r"^([A-Z][A-Z0-9]{0,7}-\d+(?:-\d+)*)(?=[\s:：、.（(]|$)[\s:：、.]*(.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")
# ----2026-12-19 02:50 条目识别太松 PBE-30e
_XREF = re.compile(r"\b([A-Z][A-Z0-9]{0,7})-\d+")


def index_file(path: str, data: bytes | None) -> dict | None:
    """返回 {heads, refs, xref}；不是文本或太大返回 None。"""
    if data is None or len(data) > MAX_BYTES or b"\0" in data[:8192]:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", "replace")
    out = {"heads": [], "refs": [], "xref": []}
    low = path.lower()
    if low.endswith((".md", ".markdown")):
        # PBE-30（2026-12-19 02:50 改严）：条目 = 二到四级标题、标题以 XX-n 编号开头；代码块里的行不算；
        # 同一编号只记第一次；一个编号条目都没有的文件不算手册（大屏放进「其他文档」）
        fence, seen = False, set()
        for line in text.split("\n"):
            if _FENCE.match(line):
                fence = not fence
                continue
            if fence:
                continue
            m = _HEAD.match(line.rstrip("\r"))
            if not m or len(m.group(1)) < 2:
                continue
            e = _EID.match(m.group(2).strip())
            if not e or e.group(1) in seen:
                continue
            seen.add(e.group(1))
            out["heads"].append([e.group(1)[:40], (e.group(2).strip() or e.group(1))[:120], len(m.group(1))])
            if len(out["heads"]) >= MAX_HEADS:
                break
        out["xref"] = sorted({x for x in _XREF.findall(text)})[:60]
        out["refs"] = [r for r in _MD_LINK.findall(text) if "://" not in r and not r.startswith("mailto:")][:MAX_REFS]
    else:
        refs = []
        for rx in _CODE:
            for m in rx.finditer(text):
                for part in m.group(1).split(","):
                    part = part.strip()
                    if part and len(part) <= 200:
                        refs.append(part)
                if len(refs) >= MAX_REFS:
                    break
        out["refs"] = list(dict.fromkeys(refs))[:MAX_REFS]
    return out


class Resolver:
    """把引用原文解析到项目里实际存在的路径。"""

    def __init__(self, paths):
        self.paths = list(paths)
        self.index = {p: i for i, p in enumerate(self.paths)}
        self.by_tail = {}                       # 去扩展名的末尾 1~3 段 → 路径列表
        for p in self.paths:
            stem = p.rsplit(".", 1)[0] if "." in p.rsplit("/", 1)[-1] else p
            segs = stem.split("/")
            for k in (1, 2, 3):
                if len(segs) >= k:
                    self.by_tail.setdefault("/".join(segs[-k:]), []).append(p)
            if segs[-1] in ("__init__", "index", "mod", "init") and len(segs) >= 2:
                for k in (1, 2, 3):
                    if len(segs) - 1 >= k:
                        self.by_tail.setdefault("/".join(segs[-1 - k:-1]), []).append(p)

    def _pick(self, src, cands):
        if not cands:
            return None
        d = src.rsplit("/", 1)[0]
        return max(cands, key=lambda c: (len(posixpath.commonprefix([c, d])), -len(c)))

    def resolve(self, src: str, ref: str):
        ref = ref.strip().strip("\"'<>").replace("\\", "/").lstrip("%@~")   # squirrel 的 %scripts/…、别名 @/…
        if not ref or ref.startswith(("http:", "https:", "mailto:")):
            return None
        base = src.rsplit("/", 1)[0] if "/" in src else ""
        cands = []
        if ref.startswith(".") and not ref.startswith("./") and not ref.startswith("../") and "/" not in ref:
            dots = len(ref) - len(ref.lstrip("."))                 # python 相对导入 from ..a.b
            up = base.split("/") if base else []
            up = up[:len(up) - (dots - 1)] if dots > 1 else up
            ref = "/".join(up + [x for x in ref.lstrip(".").split(".") if x])
            cands = [ref]
        elif ref.startswith(("./", "../")) or "/" in ref:
            cands = [posixpath.normpath(posixpath.join(base, ref)), posixpath.normpath(ref.lstrip("/"))]
        else:
            cands = [posixpath.normpath(posixpath.join(base, ref))]
            if "." in ref and not ref.endswith(EXTS):
                cands.append(ref.replace(".", "/"))
            cands.append(ref)
        for c in cands:
            if c.startswith(".."):
                continue
            if c in self.index:
                return c
            for e in EXTS:
                if c + e in self.index:
                    return c + e
            for f in INDEX_FILES:
                if f"{c}/{f}" in self.index:
                    return f"{c}/{f}"
        tail = cands[-1].rsplit(".", 1)[0] if cands[-1].endswith(EXTS) else cands[-1]
        tail = "/".join([x for x in tail.split("/") if x not in ("", ".", "..")][-3:])
        hit = self._pick(src, [p for p in self.by_tail.get(tail, []) if p != src])
        return hit


def resolve_all(paths, refs_by_path: dict, limit: int = 20000) -> list:
    r = Resolver(paths)
    out, seen = [], set()
    for src, refs in refs_by_path.items():
        i = r.index.get(src)
        if i is None:
            continue
        for ref in refs:
            dst = r.resolve(src, ref)
            if dst and dst != src:
                k = (i, r.index[dst])
                if k not in seen:
                    seen.add(k)
                    out.append(list(k))
                    if len(out) >= limit:
                        return out
    return out
