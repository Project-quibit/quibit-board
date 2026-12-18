# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""步的捕获（PBL-3、PBL-7、PBO-1、PBO-5-3）：读声明的文件、算 blob 与行数、生成步本体。

在守护进程的 git 工作线程里调用；声明的文件不起 git 子进程（只用常驻 cat-file）。
"""

from __future__ import annotations

import difflib
import os
import unicodedata
import zlib

from pbcore import cbor, linemap, objects as O, privacy

from .gitlayer import Git

BIG_FILE = 2 * 1024 * 1024


def _is_binary(b: bytes) -> bool:
    return b"\0" in b[:8000]


def line_counts(old: bytes | None, new: bytes | None) -> dict:
    """difflib 的 replace 块记为 mod，其余记 add / del（PBO-1）。"""
    if (old and (_is_binary(old) or len(old) > BIG_FILE)) or (new and (_is_binary(new) or len(new) > BIG_FILE)):
        return {"add": 0, "del": 0, "mod": 0, "bin": True}
    a = old.decode("utf-8", "replace").splitlines() if old else []
    b = new.decode("utf-8", "replace").splitlines() if new else []
    add = dele = mod = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "replace":
            m = min(i2 - i1, j2 - j1)
            mod += m
            add += (j2 - j1) - m
            dele += (i2 - i1) - m
        elif tag == "insert":
            add += j2 - j1
        elif tag == "delete":
            dele += i2 - i1
    return {"add": add, "del": dele, "mod": mod, "bin": False}


class Snapshot:
    """影子 index 当前内容的缓存：path -> (mode, oid)。来源依次是本次会话写入过的条目、上一个影子 tree。"""

    def __init__(self, git: Git, base_tree: str):
        self.git = git
        self.base_tree = base_tree
        self.known: dict = {}

    def lookup(self, path: str):
        if path in self.known:
            return self.known[path]
        v = self.git.tree_lookup(self.base_tree, path) if self.base_tree else None
        self.known[path] = v
        return v

    def set(self, path: str, mode_oid):
        self.known[path] = mode_oid

    def rebase(self, tree: str):
        self.base_tree = tree
        self.known.clear()


def capture_files(git: Git, snap: Snapshot, paths: list, with_patch: bool = False):
    """返回 (files 项列表, index 条目列表, 补丁片段 {path: diff})。只收有变化的文件。"""
    files, entries, patches = [], [], {}
    seen = set()
    for raw in paths:
        p = privacy.safe_rel_path(raw)
        if p is None or p in seen or (git.children and p.partition("/")[0] not in git.children):
            continue
        seen.add(p)
        full = os.path.join(git.top, *p.split("/"))
        prev = snap.lookup(p)
        old_oid = prev[1] if prev else None
        if os.path.islink(full):
            continue
        if os.path.isfile(full):
            oid = git.hash_file(p)
            if oid == old_oid:
                continue
            # ----2026-12-18 17:10 按 git clean 过滤后的内容算行数和改动块，不按磁盘字节（CRLF 不再整文件算改） PBG-33-2s
            data = git.read_blob(oid)
            if data is None:
                with open(full, "rb") as f:
                    data = f.read()
            # ----2026-12-18 17:10 按 git clean 过滤后的内容算行数和改动块，不按磁盘字节（CRLF 不再整文件算改） PBG-33-2e
            old = git.read_blob(old_oid) if old_oid else None
            mode = prev[0] if prev and prev[0] in ("100644", "100755") else "100644"
            lc = line_counts(old, data)
            op = "M" if old_oid else "A"
            entries.append((mode, oid, p))
            snap.set(p, (mode, oid))
        else:
            if not old_oid:
                continue
            old = git.read_blob(old_oid)
            data, oid, op = None, None, "D"
            lc = line_counts(old, None)
            entries.append(("0", None, p))
            snap.set(p, None)
        item = {"path": nfc(p), "op": op, "add": lc["add"], "del": lc["del"], "mod": lc["mod"],
                "cells": [O.file_cell(nfc(p))]}
        if old_oid:
            item["before"] = bytes.fromhex(old_oid)
        if oid:
            item["after"] = bytes.fromhex(oid)
        if lc["bin"]:
            item["bin"] = True
        elif op == "M":
            item["hunks"] = linemap.hunks(old, data)   # 按行判定冲突（PBG-34）
        files.append(item)
        if with_patch and not lc["bin"]:
            patches[p] = unified(p, old, data)
    return files, entries, patches


def unified(path: str, old: bytes | None, new: bytes | None) -> str:
    a = old.decode("utf-8", "replace").splitlines(True) if old else []
    b = new.decode("utf-8", "replace").splitlines(True) if new else []
    return "".join(difflib.unified_diff(a, b, "a/" + path, "b/" + path))


def collapse_files(files: list) -> list:
    """超过 64 个文件时按顶层目录合并成 B 项（PBG-5）。"""
    if len(files) <= O.FILES_MAX:
        return files
    groups: dict = {}
    for f in files:
        top = f["path"].split("/")[0] if "/" in f["path"] else "."
        g = groups.setdefault(top, {"path": top, "op": "B", "add": 0, "del": 0, "mod": 0, "n": 0, "cells": []})
        g["add"] += f["add"]
        g["del"] += f["del"]
        g["mod"] += f["mod"]
        g["n"] += 1
    out = list(groups.values())[: O.FILES_MAX]
    return out


def nfc(p: str) -> str:
    """路径按 NFC 规范后再算格子（PBG-33-3）：mac 上的 NFD 写法和其他系统算成同一个文件。"""
    return unicodedata.normalize("NFC", p)


def make_step(kind: str, intent: str, files: list, refs=(), lease=(), resolves=(), lane_seq=0, t=0,
              reverts=(), git=None, test=None) -> dict:
    intent = privacy.clip_bytes(privacy.scrub_text(intent or "", O.INTENT_MAX_CHARS), O.INTENT_MAX_BYTES)
    step = {
        "v": O.OBJ_VERSION, "kind": kind, "intent": intent,
        "files": collapse_files(files),
        "refs": [privacy.scrub_text(r, 40) for r in list(refs)[: O.REFS_MAX]],
        "lease": [str(x)[:40] for x in list(lease)[: O.LEASE_MAX]],
        "resolves": [x for x in list(resolves)[: O.RESOLVES_MAX]],
        "lane_seq": int(lane_seq), "t": int(t),
    }
    if reverts:
        step["reverts"] = [bytes(x) for x in list(reverts)[: O.RESOLVES_MAX]]   # PBG-33-16：撤销是新的一步，原步保留
    if test:
        step["test"] = {"result": test["result"], "cmd": privacy.scrub_text(str(test.get("cmd", "")), 300)[:300],
                        "ms": int(test.get("ms", 0))}
    if git:
        step["git"] = {str(k)[:16]: (v if isinstance(v, bool) else str(v)[:80]) for k, v in list(git.items())[:8]}
    # 改动块太多装不下一步时，从块最多的文件开始去掉块，那些文件退回按整个文件判定（PBG-34-4）
    while len(cbor.dumps(step)) > O.STEP_MAX - 256:
        fs = [f for f in step["files"] if f.get("hunks")]
        if not fs:
            break
        max(fs, key=lambda f: len(f["hunks"])).pop("hunks")
    return step


def undeclared_files(git: Git, t1: str, t2: str, snap: Snapshot) -> list:
    """全量扫描得到的改动（PBL-7）。"""
    files = []
    for d in git.diff_trees(t1, t2, renames=True):
        p = d["path"]
        st = d["status"]
        op = {"A": "A", "D": "D", "R": "R"}.get(st, "M")
        add, dele = d["add"], d["del"]
        mod = min(add, dele) if op in ("M", "R") else 0
        item = {"path": nfc(p), "op": op, "add": add - mod, "del": dele - mod, "mod": mod, "cells": [O.file_cell(nfc(p))]}
        if op == "R" and d.get("from"):                      # PBG-33-4：按 git 的相似度推断改名，记成 R 旧→新
            item["from"] = nfc(d["from"])
            item["cells"].append(O.file_cell(item["from"]))
        nm = d["new_mode"] if d["new"] else d["old_mode"]
        if nm in ("100755", "120000", "160000") or (d["old"] and d["new"] and d["old_mode"] != d["new_mode"]):
            item["mode"] = nm                                # PBG-33-6、33-7：可执行位、符号链接、子模块指针
        if d["old"]:
            item["before"] = bytes.fromhex(d["old"])
        if d["new"]:
            item["after"] = bytes.fromhex(d["new"])
        if d["bin"]:
            item["bin"] = True
        elif op == "M" and d["old"] and d["new"] and nm not in ("120000", "160000") and d["old"] != d["new"]:
            try:
                item["hunks"] = linemap.hunks(git.read_blob(d["old"]), git.read_blob(d["new"]))   # PBG-34
            except Exception:
                pass                                   # 读不到 blob 就按整个文件算
        files.append(item)
        snap.set(p, (d["new_mode"], d["new"]) if d["new"] else None)
        if d.get("from"):
            snap.set(d["from"], None)
    return files


def pack_patch(patches: dict):
    """补丁段：CBOR 映射再 zlib（PBO-5-3）。超过 512 KB 时丢掉最大的文件，直到放得下。"""
    if not patches:
        return None
    items = dict(patches)
    while items:
        blob = zlib.compress(cbor.dumps(items), 6)
        if len(blob) <= O.PATCH_MAX:
            return blob
        biggest = max(items, key=lambda k: len(cbor.dumps(items[k])))
        del items[biggest]
    return None


def unpack_patch(blob: bytes) -> dict:
    return cbor.loads(zlib.decompress(blob), canonical=True)
