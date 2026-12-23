# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""本地 git 层（PBL-1 至 PBL-8，对应 PBG-7）。

只通过本机 git 命令行操作，另在 Python 里计算 blob ID、写松散对象（PBL-3）。
所有影子操作都用独立的 GIT_INDEX_FILE，不碰用户的 HEAD、分支和暂存区。
本模块的方法都是阻塞的，守护进程放在唯一的 git 工作线程里调用。
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import re
import subprocess
import threading
import zlib

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
ZERO_OID = "0" * 40
REGION_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class GitError(RuntimeError):
    pass


def blob_id(data: bytes) -> str:
    h = hashlib.sha1()
    h.update(b"blob %d\0" % len(data))
    h.update(data)
    return h.hexdigest()


def _base_env() -> dict:
    env = dict(os.environ)
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY"):
        env.pop(k, None)
    env.update({
        "GIT_AUTHOR_NAME": "pb", "GIT_AUTHOR_EMAIL": "pb@invalid",
        "GIT_COMMITTER_NAME": "pb", "GIT_COMMITTER_EMAIL": "pb@invalid",
        "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
    })
    return env


class CatFile:
    """常驻的 `git cat-file --batch`，读旧内容不必每次起进程（PBL-3）。"""

    def __init__(self, git: "Git"):
        self.git = git
        self.p = None
        self.lock = threading.Lock()

    def _start(self):
        self.p = subprocess.Popen(
            ["git", "-C", self.git.git_root, "cat-file", "--batch"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_base_env(), creationflags=_NO_WINDOW)

    def get(self, rev: str):
        """返回 (类型, 对象 ID, 内容)；对象不存在返回 None。"""
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                self._start()
            self.p.stdin.write(rev.encode("utf-8") + b"\n")
            self.p.stdin.flush()
            header = self.p.stdout.readline()
            if not header or header.endswith(b"missing\n") or header.endswith(b"ambiguous\n"):
                return None
            oid, typ, size = header.split()
            data = self.p.stdout.read(int(size))
            self.p.stdout.read(1)
            return typ.decode(), oid.decode(), data

    def close(self):
        with self.lock:
            if self.p and self.p.poll() is None:
                try:
                    self.p.stdin.close()
                    self.p.wait(timeout=2)
                except Exception:
                    self.p.kill()
            self.p = None


class HashObject:
    """常驻的 `git hash-object -w --stdin-paths`：按路径应用 autocrlf / clean 过滤，
    保证 blob ID 与 `git add` 得到的一致（PBL-3，BH-2）。"""

    def __init__(self, git: "Git"):
        self.git = git
        self.p = None
        self.lock = threading.Lock()

    def hash_path(self, path: str) -> str:
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                self.p = subprocess.Popen(
                    ["git", "-C", self.git.top, "hash-object", "-w", "--stdin-paths"], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_base_env(), creationflags=_NO_WINDOW)
            self.p.stdin.write(path.encode("utf-8") + b"\n")
            self.p.stdin.flush()
            line = self.p.stdout.readline().decode().strip()
            if len(line) != 40:
                raise GitError(f"hash-object failed for {path}")
            return line

    def close(self):
        with self.lock:
            if self.p and self.p.poll() is None:
                try:
                    self.p.stdin.close()
                    self.p.wait(timeout=2)
                except Exception:
                    self.p.kill()
            self.p = None


class Git:
    def __init__(self, workdir: str, create=False):
        root=Path(workdir).resolve()
        self.children={}
        if not (root/".git").exists() and all((root/n/".git").exists() for n in ("code","docs")):
            mirror=root/".pb"/"workspace"
            if mirror.resolve()!=mirror:
                raise GitError("unsafe workspace path")
            if not (mirror/".git").is_dir():
                if not create:
                    raise GitError("run pb init at the project root first")
                self._run_raw(["git","init","-q","--object-format=sha1",str(mirror)],env=_base_env())
            workdir=str(mirror)
            for name in ("code","docs"):
                child=Git(str(root/name))
                if Path(child.top).resolve()!=root/name or child.object_format()!="sha1":
                    raise GitError("expected independent SHA-1 repositories")
                self.children[name]=child
        out = self._run_raw(["git", "-C", workdir, "rev-parse", "--path-format=absolute",
                             "--show-toplevel", "--git-dir", "--git-common-dir"], env=_base_env())
        top, gdir, common = out.decode("utf-8").splitlines()[:3]
        self.top = os.path.normpath(top)
        self.git_root=self.top
        if self.children:
            self.top=str(root)
        self.git_dir = os.path.normpath(gdir)
        self.common_dir = os.path.normpath(common)
        self.pb_dir = os.path.join(self.git_dir, "pb")
        self.cat = CatFile(self)
        self.hasher = HashObject(self)

    # ------------------------------------------------------------ 基础

    @staticmethod
    def _run_raw(args, input=None, env=None, check=True) -> bytes:
        p = subprocess.run(args, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, creationflags=_NO_WINDOW)
        if check and p.returncode != 0:
            raise GitError(f"{' '.join(args[3:5])} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
        return p.stdout

    def run(self, *args, input: bytes | None = None, index: str | None = None, check=True) -> bytes:
        env = _base_env()
        if index:
            env["GIT_INDEX_FILE"] = index
        return self._run_raw(["git", "-C", self.git_root, *args], input=input, env=env, check=check)

    def run_rc(self, *args, index: str | None = None) -> tuple:
        env = _base_env()
        if index:
            env["GIT_INDEX_FILE"] = index
        p = subprocess.run(["git", "-C", self.git_root, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, creationflags=_NO_WINDOW)
        return p.returncode, p.stdout

    def close(self):
        for child in self.children.values():
            child.close()
        self.cat.close()
        self.hasher.close()

    def object_format(self) -> str:
        rc, out = self.run_rc("rev-parse", "--show-object-format")
        return out.decode().strip() if rc == 0 else "sha1"

    def rev(self, ref: str):
        rc, out = self.run_rc("rev-parse", "-q", "--verify", ref + "^{commit}")
        return out.decode().strip() if rc == 0 else None

    def head(self):
        return self.rev("HEAD")

    def head_marker(self):
        """HEAD 变化的廉价探测：reflog 文件的大小与修改时间（PBL-6-1）。"""
        if self.children:
            return tuple(g.head_marker() for g in self.children.values())
        p = os.path.join(self.git_dir, "logs", "HEAD")
        try:
            st = os.stat(p)
            return (st.st_size, st.st_mtime_ns)
        except OSError:
            return None

    # ------------------------------------------------------------ 对象（PBL-3）

    def hash_file(self, path: str) -> str:
        """把工作区文件按 git 过滤规则写成 blob，返回 ID。"""
        if self.children:
            name,_,rel=path.partition("/")
            if name not in self.children or not rel:
                raise GitError("outside project repositories")
            child=self.children[name]
            oid=child.hash_file(rel)
            return self.write_blob(child.read_blob(oid))
        return self.hasher.hash_path(path)

    def write_blob(self, data: bytes) -> str:
        oid = blob_id(data)
        d = os.path.join(self.common_dir, "objects", oid[:2])
        path = os.path.join(d, oid[2:])
        if os.path.exists(path):
            return oid
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, f"tmp_pb_{os.getpid()}_{threading.get_ident()}_{oid[2:8]}")
        with open(tmp, "wb") as f:
            f.write(zlib.compress(b"blob %d\0" % len(data) + data, 1))
        try:
            os.replace(tmp, path)
        except OSError:
            if not os.path.exists(path):
                raise
            os.unlink(tmp)
        return oid

    def read_blob(self, oid: str):
        r = self.cat.get(oid)
        return r[2] if r and r[0] == "blob" else None

    def tree_entry(self, tree: str, path: str):
        """返回 (blob ID, 内容)；不存在返回 None。"""
        r = self.cat.get(f"{tree}:{path}")
        if not r or r[0] != "blob":
            return None
        return r[1], r[2]

    def tree_lookup(self, tree: str, path: str):
        """沿路径逐层读 tree 对象（经常驻 cat-file），返回 (mode, oid) 或 None。"""
        cur = tree
        parts = path.split("/")
        for i, name in enumerate(parts):
            r = self.cat.get(cur)
            if not r or r[0] != "tree":
                return None
            found = None
            for mode, nm, oid in parse_tree(r[2]):
                if nm == name:
                    found = (mode, oid)
                    break
            if not found:
                return None
            if i == len(parts) - 1:
                return found
            if found[0] != "40000":
                return None
            cur = found[1]
        return None

    def ls_tree_modes(self, tree: str, paths: list) -> dict:
        if not paths:
            return {}
        out = self.run("ls-tree", "-z", tree, "--", *paths)
        res = {}
        for rec in out.split(b"\0"):
            if not rec:
                continue
            meta, p = rec.split(b"\t", 1)
            mode, typ, oid = meta.decode().split()
            res[p.decode("utf-8")] = (mode, oid)
        return res

    # ------------------------------------------------------------ 影子 index（PBL-2）

    def shadow_index(self, region: str, machine: str) -> str:
        return os.path.join(self.pb_dir, f"index-{region}-{machine}")

    def shadow_init(self, index: str) -> None:
        os.makedirs(os.path.dirname(index), exist_ok=True)
        if os.path.exists(index):
            return
        if self.head():
            self.run("read-tree", "HEAD", index=index)
        else:
            self.run("read-tree", "--empty", index=index)

    def shadow_update(self, index: str, entries: list) -> None:
        """entries: [(mode, oid 或 None 表示删除, path)]。"""
        if not entries:
            return
        buf = []
        for mode, oid, path in entries:
            if oid is None:
                buf.append(f"0 {ZERO_OID}\t{path}")
            else:
                buf.append(f"{mode} {oid}\t{path}")
        data = ("\0".join(buf) + "\0").encode("utf-8")
        self.run("update-index", "-z", "--index-info", input=data, index=index)

    def shadow_write_tree(self, index: str) -> str:
        return self.run("write-tree", index=index).decode().strip()

    def shadow_add_all(self, index: str, exclude: list) -> None:
        if self.children:
            self.workspace_scan(index,exclude)
            return
        args = ["add", "-A", "--", "."]
        args += [f":(exclude,literal){p}" for p in exclude]
        self.run(*args, index=index)

    def workspace_scan(self,index,exclude):
        def listing(data):
            files={}
            for row in data.split(b"\0"):
                if row:
                    meta,path=row.split(b"\t",1)
                    mode,oid,_=meta.decode().split()
                    files[path.decode()]=(mode,oid)
            return files
        before=listing(self.run("ls-files","-sz",index=index))
        after={}
        for name,child in self.children.items():
            if Path(child.top).resolve()!=Path(self.top)/name:
                raise GitError("workspace moved")
            scratch=index+"-"+name
            child.run("read-tree",child.head() or "--empty",index=scratch)
            child.shadow_add_all(scratch,[])
            for rel,(mode,oid) in listing(child.run("ls-files","-sz",index=scratch)).items():
                path=name+"/"+rel
                if mode not in ("100644","100755") or path in exclude:
                    continue
                after[path]=(mode,oid)
                if before.get(path)!=(mode,oid):
                    self.write_blob(child.read_blob(oid))
        updates=[("0",None,p) for p in before if p not in after and p not in exclude]
        updates.extend((mode,oid,p) for p,(mode,oid) in after.items() if before.get(p)!=(mode,oid))
        self.shadow_update(index,updates)

    def diff_trees(self, t1: str, t2: str, renames: bool = False) -> list:
        """返回 [{path, status, old_mode, new_mode, old, new, add, del, bin, from?}]。
        renames=True 时按 git 默认的 50% 相似度推断改名（PBG-33-4）。"""
        rn = ["-M50%"] if renames else ["--no-renames"]
        raw = self.run("diff-tree", "-r", "-z", "--raw", *rn, t1, t2)
        recs = raw.split(b"\0")
        items, i = {}, 0
        while i < len(recs) - 1:
            meta = recs[i].decode()
            if not meta.startswith(":"):
                i += 1
                continue
            om, nm, oo, no, st = meta[1:].split()
            src = None
            if st[0] in "RC":
                src, path = recs[i + 1].decode("utf-8"), recs[i + 2].decode("utf-8")
                i += 3
            else:
                path = recs[i + 1].decode("utf-8")
                i += 2
            items[path] = {"path": path, "status": st[0], "old_mode": om, "new_mode": nm,
                           "old": None if oo == ZERO_OID else oo, "new": None if no == ZERO_OID else no,
                           "add": 0, "del": 0, "bin": False}
            if src:
                items[path]["from"] = src
        ns = self.run("diff-tree", "-r", "-z", "--numstat", *rn, t1, t2)
        recs = ns.split(b"\0")
        j = 0
        while j < len(recs):
            rec = recs[j]
            j += 1
            if not rec:
                continue
            parts = rec.split(b"\t", 2)
            if len(parts) != 3:
                continue
            a, d, p = parts
            if p == b"" and j + 1 < len(recs):          # 改名：numstat -z 的格式是 「加\t删\t」 后跟旧路径、新路径
                p = recs[j + 1]
                j += 2
            p = p.decode("utf-8")
            if p in items:
                if a == b"-":
                    items[p]["bin"] = True
                else:
                    items[p]["add"], items[p]["del"] = int(a), int(d)
        return list(items.values())

    # ------------------------------------------------------------ 影子链（PBL-4、PBL-5）

    @staticmethod
    def wip_ref(region, machine):
        return f"refs/pb/{region}/{machine}/wip"

    @staticmethod
    def acked_ref(region, machine):
        return f"refs/pb/{region}/{machine}/acked"

    def commit_tree(self, tree: str, parent, message: str) -> str:
        args = ["commit-tree", tree]
        if parent:
            args += ["-p", parent]
        return self.run(*args, input=message.encode("ascii")).decode().strip()

    def update_ref(self, ref: str, new: str, old=None) -> None:
        if not ref.startswith("refs/pb/"):
            raise GitError("only refs/pb/* may be written")
        args = ["update-ref", ref, new]
        if old is not None:
            args.append(old or ZERO_OID)
        self.run(*args)

    def delete_ref(self, ref: str) -> None:
        if not ref.startswith("refs/pb/"):
            raise GitError("only refs/pb/* may be written")
        self.run("update-ref", "-d", ref, check=False)

    def commit_body(self, cid: str) -> str:
        r = self.cat.get(cid)
        if not r or r[0] != "commit":
            raise GitError(f"not a commit: {cid}")
        raw = r[2].decode("utf-8", "replace")
        head, _, body = raw.partition("\n\n")
        parents = [ln[7:] for ln in head.splitlines() if ln.startswith("parent ")]
        tree = head.splitlines()[0][5:]
        return body, parents, tree

    def rev_list(self, tip: str, exclude=None, limit=None) -> list:
        args = ["rev-list", "--reverse", "--first-parent"]
        if limit:
            args.append(f"--max-count={int(limit)}")
        args.append(tip)
        if exclude:
            args.append("^" + exclude)
        out = self.run(*args).decode().split()
        return out

    def is_ancestor(self, a: str, b: str) -> bool:
        return self.run_rc("merge-base", "--is-ancestor", a, b)[0] == 0

    # ------------------------------------------------------------ notes 与提交信息（PBL-6）

    def notes_add(self, commit: str, text: str) -> None:
        self.run("notes", "--ref=pb", "add", "-f", "-m", text, commit)

    def notes_show(self, commit: str):
        rc, out = self.run_rc("notes", "--ref=pb", "show", commit)
        return out.decode("utf-8").strip() if rc == 0 else None

    def commit_info(self, cid: str) -> dict:
        meta = self.run("show", "-s", "--format=%an%x00%at%x00%P%x00%s", cid).decode("utf-8", "replace").strip()
        name, t, parents, subject = (meta.split("\0") + ["", "", "", ""])[:4]
        ns = self.run("diff-tree", "-r", "-z", "--numstat", "--root", "--no-commit-id", cid)
        files = add = dele = 0
        for rec in ns.split(b"\0"):
            parts = rec.split(b"\t", 2)
            if len(parts) == 3:
                files += 1
                if parts[0] != b"-":
                    add += int(parts[0])
                    dele += int(parts[1])
        # ----2026-12-18 11:18 提交时间字段改名 time，避免展开进 git.link 消息时覆盖类型键 t PBV-14s
        return {"commit": cid, "author": name, "time": int(t or 0), "files": files, "add": add, "del": dele,
                "parents": parents.split(), "subject": subject}
        # ----2026-12-18 11:18 提交时间字段改名 time，避免展开进 git.link 消息时覆盖类型键 t PBV-14e

    def main_ref(self):
        """PBD-39：远程主干的提交号，没有返回 None。"""
        rc, out = self.run_rc("for-each-ref", "--format=%(refname)", "refs/remotes")
        refs = out.decode("utf-8", "replace").split() if rc == 0 else []
        for tail in ("/HEAD", "/main", "/master"):
            for r in sorted((r for r in refs if r.count("/") == 3 and r.endswith(tail)), key=lambda r: not r.startswith("refs/remotes/origin/")):
                if (cid := self.rev(r)):
                    return cid
        return None

    def orphans(self, old: str, limit: int = 200):
        """PBD-39：从 old 往回、已不在任何分支、标签和 HEAD 上的提交；old 已被清理返回 None。"""
        rc, out = self.run_rc("rev-list", f"-n{int(limit)}", old, "--not", "HEAD", "--branches", "--tags", "--remotes")
        return out.decode().split() if rc == 0 else None

    def history(self, limit: int = 300, tips=("HEAD",)) -> list:
        """PBD-30：HEAD 往回最近 limit 个提交，带父提交、作者名、时间、说明首行和改动统计。"""
        try:
            out = self.run("log", "--topo-order", f"-n{int(limit)}", "--shortstat",
                           "--format=%x1e%H%x00%P%x00%an%x00%at%x00%s", *tips)
        except Exception:
            return []
        res = []
        for rec in out.decode("utf-8", "replace").split("\x1e"):
            rec = rec.strip("\n")
            if not rec:
                continue
            head, _, stat = rec.partition("\n")
            f = head.split("\0")
            if len(f) < 5:
                continue
            files = add = dele = 0
            m = re.search(r"(\d+) files? changed", stat)
            files = int(m.group(1)) if m else 0
            m = re.search(r"(\d+) insertions?", stat)
            add = int(m.group(1)) if m else 0
            m = re.search(r"(\d+) deletions?", stat)
            dele = int(m.group(1)) if m else 0
            res.append({"commit": f[0], "parents": f[1].split() if f[1] else [], "author": f[2], "time": int(f[3] or 0),
                        "subject": f[4], "files": files, "add": add, "del": dele})
        return res

    def new_commits(self, since, head: str, limit: int = 50) -> list:
        if since and since != head and self.rev(since) and self.is_ancestor(since, head):
            return self.rev_list(head, exclude=since, limit=None)[-limit:]
        if since == head:
            return []
        return [head]


def parse_tree(data: bytes):
    i = 0
    while i < len(data):
        sp = data.index(b" ", i)
        nul = data.index(b"\0", sp)
        mode = data[i:sp].decode()
        name = data[sp + 1:nul].decode("utf-8", "replace")
        oid = data[nul + 1:nul + 21].hex()
        yield mode, name, oid
        i = nul + 21


# ---------------------------------------------------------------- 影子提交信息编解码（PBL-4）


def encode_message(region, machine, mseq, meta_b: bytes, sig: bytes, steps: list, patch) -> str:
    b64 = lambda b: base64.b64encode(b).decode("ascii")
    lines = [f"pb {region} {machine} mseq={mseq} steps={len(steps)}", "",
             f"pb-bundle: {b64(meta_b)}", f"pb-sig: {b64(sig)}"]
    lines += [f"pb-step: {b64(s)}" for s in steps]
    if patch is not None:
        lines.append(f"pb-patch: {b64(patch)}")
    return "\n".join(lines) + "\n"


def decode_message(body: str) -> dict:
    out = {"meta": None, "sig": None, "steps": [], "patch": None}
    for ln in body.splitlines():
        k, _, v = ln.partition(": ")
        if k == "pb-bundle":
            out["meta"] = base64.b64decode(v)
        elif k == "pb-sig":
            out["sig"] = base64.b64decode(v)
        elif k == "pb-step":
            out["steps"].append(base64.b64decode(v))
        elif k == "pb-patch":
            out["patch"] = base64.b64decode(v)
    if out["meta"] is None or out["sig"] is None:
        raise GitError("shadow commit without bundle")
    return out
