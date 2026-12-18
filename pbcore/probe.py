# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PBD-31：运行时探测记录。每行一条：
  {"a": "调用方文件", "b": "被调用文件", "n": 1, "t": 时间}
  PBPROBE 调用方文件 被调用文件 [次数]
路径相对仓库根。这里只解析和汇总，不碰网络。"""

import json
import os
import re
import sys
import time

MAX_PAIRS = 2000
_TEXT = re.compile(r"PBPROBE\s+(\S+)\s+(\S+)(?:\s+(\d{1,9}))?")


def _rel(p):
    p = str(p or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def parse_lines(lines, now=None):
    """返回 {(a, b): [次数, 最后时间]}；看不懂的行跳过。"""
    now = time.time() if now is None else now
    out = {}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        a = b = None
        n, t = 1, now
        if line.startswith("{"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            a, b = _rel(o.get("a")), _rel(o.get("b"))
            n = o.get("n", 1) if type(o.get("n", 1)) is int else 1
            t = o.get("t", now) if type(o.get("t", now)) in (int, float) else now
        else:
            m = _TEXT.search(line)
            if not m:
                continue
            a, b, n = _rel(m.group(1)), _rel(m.group(2)), int(m.group(3) or 1)
        if not a or not b or a == b or not 0 < n <= 10**9:
            continue
        cur = out.setdefault((a, b), [0, 0.0])
        cur[0] += n
        cur[1] = max(cur[1], float(t))
    return out


def to_pairs(agg):
    """按次数从多到少，最多 MAX_PAIRS 对：[[a, b, n, t]]。"""
    rows = sorted(agg.items(), key=lambda kv: -kv[1][0])[:MAX_PAIRS]
    return [[a, b, min(n, 10**9), t] for (a, b), (n, t) in rows]


def read_new(path, offsets_file=None):
    """读文件；给了 offsets_file 时只读上次之后新增的部分（文件变短就从头读）。"""
    start = 0
    offs = {}
    if offsets_file and os.path.exists(offsets_file):
        try:
            offs = json.load(open(offsets_file, encoding="utf-8"))
        except (OSError, ValueError):
            offs = {}
    key = os.path.abspath(path)
    size = os.path.getsize(path)
    start = offs.get(key, 0) if offsets_file else 0
    if start > size:
        start = 0
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    cut = data.rfind(b"\n") + 1 if offsets_file else len(data)   # 只读完整的行，半行留到下次
    if offsets_file:
        offs[key] = start + cut
        os.makedirs(os.path.dirname(offsets_file), exist_ok=True)
        json.dump(offs, open(offsets_file, "w", encoding="utf-8"))
    return data[:cut].decode("utf-8", "replace").splitlines()


# ---------------------------------------------------------------- Python 记录器
def trace_main(argv):
    """python -m pbcore.probe OUT ROOT 脚本 参数…：记录仓库内不同文件之间的函数调用。"""
    import atexit
    import runpy
    import threading
    out, root, script, *rest = argv
    root = os.path.normcase(os.path.abspath(root))
    count = {}
    known = {}

    def rel(fn):
        r = known.get(fn)
        if r is None:
            ap = os.path.normcase(os.path.abspath(fn)) if fn and not fn.startswith("<") else ""
            r = os.path.relpath(ap, root).replace("\\", "/") if ap.startswith(root + os.sep) else ""
            known[fn] = r
        return r

    def prof(frame, event, arg):
        if event != "call" or frame.f_back is None:
            return
        a, b = rel(frame.f_back.f_code.co_filename), rel(frame.f_code.co_filename)
        if a and b and a != b:
            count[(a, b)] = count.get((a, b), 0) + 1

    def dump():
        sys.setprofile(None)
        now = time.time()
        with open(out, "w", encoding="utf-8") as f:
            for (a, b), n in count.items():
                f.write(json.dumps({"a": a, "b": b, "n": n, "t": now}, ensure_ascii=False) + "\n")

    atexit.register(dump)
    sys.argv = [script, *rest]
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    threading.setprofile(prof)
    sys.setprofile(prof)
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    trace_main(sys.argv[1:])
