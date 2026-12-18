# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-84：公开仓与本地目录同步。新覆盖旧；被覆盖、删除的旧版本先存进 refs/pb/upstream/<名> 的备份提交，可回滚。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from pbcore import pubrepo
from .gitlayer import Git, GitError, blob_id, _base_env

ADDED = ".pb-upstream-added"   # 备份提交里列出「本次新增」的路径，回滚时删掉它们
BIG_FILES, BIG_BYTES = 200, 1 << 30


class UpstreamError(Exception):
    pass


# ---------------- 托管适配器 ----------------
class Entry:
    def __init__(self, oid, algo, size, when):
        self.oid, self.algo, self.size, self._when = oid, algo, size, when

    @property
    def when(self) -> float:
        if callable(self._when):
            self._when = self._when()
        return self._when or 0.0


class HFAdapter:
    def __init__(self, canon):
        try:
            from huggingface_hub import HfApi
        except ImportError:
            raise UpstreamError("需要 huggingface_hub：python -m pip install huggingface_hub")
        kind, _, rid = canon[3:].partition("/")
        self.rid, self.rtype = rid, {"datasets": "dataset", "models": "model", "spaces": "space"}[kind]
        self.api = HfApi()

    def listing(self):
        info = self.api.repo_info(self.rid, repo_type=self.rtype)
        if getattr(info, "private", False) or getattr(info, "gated", False):
            raise UpstreamError("仓库不是公开的")
        self.head = info.sha
        out = {}
        for f in self.api.list_repo_tree(self.rid, repo_type=self.rtype, revision=self.head, recursive=True, expand=True):
            if not hasattr(f, "blob_id"):
                continue
            lc = getattr(f, "last_commit", None)
            when = lc.date.timestamp() if lc is not None and getattr(lc, "date", None) else 0.0
            if getattr(f, "lfs", None):
                out[f.path] = Entry(f.lfs.sha256, "sha256", f.size, when)
            else:
                out[f.path] = Entry(f.blob_id, "sha1", f.size, when)
        return self.head, out

    def read(self, path) -> str:
        from huggingface_hub import hf_hub_download
        return hf_hub_download(self.rid, path, repo_type=self.rtype, revision=self.head)


class GitAdapter:
    """GitHub / GitLab：无检出的部分克隆（blob 按需取）。"""

    def __init__(self, canon, url):
        home = Path(os.environ.get("PB_HOME") or Path.home() / ".pb")
        self.dir = home / "upstream-cache" / (re.sub(r"[^A-Za-z0-9._-]+", "-", canon) + ".git")
        self.url = url + ".git"

    def git(self, *a, input=None):
        return subprocess.run(["git", "-C", str(self.dir), *a], input=input, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=_base_env(), check=True).stdout

    def listing(self):
        if not (self.dir / "HEAD").exists():
            self.dir.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "-q", "--bare", "--filter=blob:none", self.url, str(self.dir)],
                           env=_base_env(), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.git("fetch", "-q", "--filter=blob:none", "origin", "+HEAD:refs/upstream/head")
        self.head = self.git("rev-parse", "refs/upstream/head").decode().strip()
        out = {}
        for row in self.git("ls-tree", "-r", "-l", "-z", self.head).split(b"\0"):
            if not row:
                continue
            meta, path = row.split(b"\t", 1)
            mode, typ, oid, size = meta.decode().split()
            if typ == "blob" and mode in ("100644", "100755"):
                p = path.decode()
                out[p] = Entry(oid, "sha1", int(size),
                               lambda p=p: float(self.git("log", "-1", "--format=%ct", self.head, "--", p).decode().strip() or 0))
        return self.head, out

    def read(self, path) -> bytes:
        return self.git("cat-file", "blob", f"{self.head}:{path}")


def adapter(canon, url):
    if canon.startswith("hf:"):
        return HFAdapter(canon)
    return GitAdapter(canon, url)


# ---------------- 本地 ----------------
def _local_id(data: bytes, algo: str) -> str:
    return blob_id(data) if algo == "sha1" else hashlib.sha256(data).hexdigest()


def _safe_rel(p: str) -> bool:
    parts = p.split("/")
    return bool(p) and not p.startswith("/") and ":" not in p and "\\" not in p and \
        all(x not in ("", ".", "..") for x in parts) and parts[0] not in (".git", ".pb")


class Sync:
    def __init__(self, repo: str, target: str, into: str | None = None, adapter_factory=adapter):
        self.g = Git(repo)
        self.canon, self.url, _, _ = pubrepo.parse(target)
        self.slug = re.sub(r"[^A-Za-z0-9._-]+", "-", self.canon)
        self.ref = f"refs/pb/upstream/{self.slug}"
        self.mpath = os.path.join(self.g.pb_dir, "upstream.json")
        try:
            self.manifest = json.load(open(self.mpath, encoding="utf-8"))
        except (OSError, ValueError):
            self.manifest = {}
        rec = self.manifest.get(self.canon) or {}
        into = into if into is not None else rec.get("into")
        if into is None:
            raise UpstreamError("第一次同步要用 --into 指定项目里的目录")
        top = Path(self.g.top).resolve()
        base = (top / into).resolve()
        if base != top and top not in base.parents:
            raise UpstreamError("--into 必须在项目目录里")
        self.into = base.relative_to(top).as_posix() if base != top else ""
        if self.into and not _safe_rel(self.into):
            raise UpstreamError("--into 不能指向 .git 或 .pb")
        self.top, self.base = top, base
        self.rec = rec if rec.get("into") == self.into else {"into": self.into, "files": {}}
        self.adapter_factory = adapter_factory

    def _full(self, rel):
        full = self.base / rel
        p = self.top
        for part in full.relative_to(self.top).parts:   # 路径上不许有符号链接
            p = p / part
            if p.is_symlink():
                raise UpstreamError(f"符号链接：{p.relative_to(self.top).as_posix()}")
        return full

    def _local(self, rel, algo, old):
        full = self._full(rel)
        if not full.is_file():
            return None, None, None
        st = full.stat()
        if old and old[2] == st.st_size and old[3] == st.st_mtime_ns:
            return old[1], st, None   # 大小和修改时间都没变：沿用上次记下的内容 ID
        data = full.read_bytes()
        return _local_id(data, algo), st, data

    def plan(self):
        ad = self.adapter_factory(self.canon, self.url)
        head, up = ad.listing()
        files = self.rec.get("files", {})
        out = {"overwrite": [], "add": [], "delete": [], "local_newer": [], "kept": [], "same": []}
        size = 0
        for rel, e in sorted(up.items()):
            if not _safe_rel(rel):
                continue
            old = files.get(rel)   # [上游 ID, 本地 ID, 大小, mtime_ns]
            lid, st, _ = self._local(rel, e.algo, old if old and len(old) == 4 else None)
            if lid is None:
                out["add"].append(rel); size += e.size or 0
                continue
            if lid == e.oid:
                out["same"].append(rel)
                continue
            if old:
                up_changed, local_changed = old[0] != e.oid, old[1] != lid
            else:
                up_changed = local_changed = True
            if up_changed and not local_changed:
                newer = "up"
            elif local_changed and not up_changed:
                newer = "local"
            else:
                newer = "up" if e.when > st.st_mtime else "local"
            if newer == "up":
                out["overwrite"].append(rel); size += e.size or 0
            else:
                out["local_newer"].append(rel)
        for rel, old in files.items():
            if rel in up or not _safe_rel(rel):
                continue
            lid, _, _ = self._local(rel, "sha1" if len(old[0]) == 40 else "sha256", old if len(old) == 4 else None)
            if lid is None:
                continue
            (out["delete"] if lid == old[1] else out["kept"]).append(rel)
        self._ad, self._head, self._up = ad, head, up
        counts = {k: len(v) for k, v in out.items()}
        n = counts["overwrite"] + counts["add"] + counts["delete"]
        return {"name": self.canon, "url": self.url, "into": self.into or ".", "head": head, "counts": counts,
                "bytes": size, "big": n > BIG_FILES or size > BIG_BYTES,
                "files": {k: v[:50] for k, v in out.items() if k != "same"}, "_all": out}

    # 备份：被覆盖 / 删除的本地旧版本进一个提交，新增的路径记在 ADDED 里
    def _backup(self, replaced, added, message):
        idx = os.path.join(self.g.pb_dir, f"upstream-{self.slug}.index")
        if os.path.exists(idx):
            os.remove(idx)
        self.g.run("read-tree", "--empty", index=idx)
        entries = []
        for rel in replaced:
            p = self._full(rel)
            entries.append(("100644", self.g.write_blob(p.read_bytes()), self._proj(rel)))
        if added:
            entries.append(("100644", self.g.write_blob("\n".join(self._proj(r) for r in added).encode("utf-8")), ADDED))
        self.g.shadow_update(idx, entries)
        tree = self.g.shadow_write_tree(idx)
        os.remove(idx)
        parent = self.g.run("rev-parse", "-q", "--verify", self.ref, check=False).decode().strip() or None
        cid = self.g.commit_tree(tree, parent, message)
        self.g.update_ref(self.ref, cid)
        return cid

    def _proj(self, rel):
        return f"{self.into}/{rel}" if self.into else rel

    def _write(self, rel, src):
        full = self._full(rel)
        full.parent.mkdir(parents=True, exist_ok=True)
        tmp = full.with_name(full.name + ".pb-upstream-tmp")
        if isinstance(src, (bytes, bytearray)):
            tmp.write_bytes(src)
        else:
            shutil.copyfile(src, tmp)
        os.replace(tmp, full)

    def _record(self, intent, paths):
        """守护进程在线就记一步（PB-84-3）；不在线也不阻塞，扫描会补上改动。"""
        try:
            from .ipc import Client
            c = Client(self.g.top, autostart=False, timeout=30).connect()
            files = paths[:500]
            c.call("declare", lane="upstream", intent=intent, files=files)
            r = c.call("commit", lane="upstream", intent=intent, files=files)
            c.close()
            return bool(r.get("ok", True))
        except Exception:
            return False

    def _save(self):
        self.manifest[self.canon] = self.rec
        tmp = self.mpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.manifest, f, ensure_ascii=False)
        os.replace(tmp, self.mpath)

    def sync(self):
        res = self.plan()
        allp = res.pop("_all")
        files = self.rec.setdefault("files", {})
        replaced = allp["overwrite"] + allp["delete"]
        changed = replaced + allp["add"]
        backup = None
        if changed:
            msg = f"pb upstream {self.canon}@{self._head[:12]} backup".encode("ascii", "replace").decode()
            backup = self._backup(replaced, allp["add"], msg)
        for rel in allp["overwrite"] + allp["add"]:
            e = self._up[rel]
            self._write(rel, self._ad.read(rel))
            data = self._full(rel).read_bytes()
            got = _local_id(data, e.algo)
            if got != e.oid:
                raise UpstreamError(f"下载内容和上游记录对不上：{rel}")
        for rel in allp["delete"]:
            self._full(rel).unlink()
            files.pop(rel, None)
        for rel in allp["same"] + allp["overwrite"] + allp["add"]:
            e, st = self._up[rel], self._full(rel).stat()
            files[rel] = [e.oid, e.oid, st.st_size, st.st_mtime_ns]
        for rel in [r for r in list(files) if r not in self._up and not self._full(r).exists()]:
            files.pop(rel)
        self.rec["head"], self.rec["synced_at"] = self._head, time.time()
        self._save()
        res["backup"] = backup
        res["recorded"] = False
        if changed:
            res["recorded"] = self._record(
                f"上游更新 {self.canon}@{self._head[:12]}，旧版备份 {backup[:12]}", [self._proj(r) for r in changed])
        return res

    def rollback(self, to: str | None = None):
        target = to or self.g.run("rev-parse", "-q", "--verify", self.ref, check=False).decode().strip()
        if not target or not re.fullmatch(r"[0-9a-f]{4,40}", target):
            raise UpstreamError("没有可回滚的备份")
        chain = self.g.run("rev-list", self.ref, check=False).decode().split()
        target = next((c for c in chain if c.startswith(target)), None)
        if not target:
            raise UpstreamError("这个提交不是本关联的备份")
        restore, added = {}, []
        for row in self.g.run("ls-tree", "-r", "-z", target).split(b"\0"):
            if not row:
                continue
            meta, path = row.split(b"\t", 1)
            p, oid = path.decode(), meta.decode().split()[2]
            if p == ADDED:
                added = [x for x in self.g.read_blob(oid).decode("utf-8").splitlines() if x]
            else:
                restore[p] = oid
        top_rel = lambda p: p[len(self.into) + 1:] if self.into else p
        for p in list(restore) + added:
            if not _safe_rel(p) or (self.into and not p.startswith(self.into + "/")):
                raise UpstreamError(f"备份里有越界路径：{p}")
        exists = [top_rel(p) for p in restore if self._full(top_rel(p)).is_file()]
        missing = [top_rel(p) for p in restore if top_rel(p) not in exists]
        drop = [top_rel(p) for p in added if self._full(top_rel(p)).is_file()]
        backup = self._backup(exists + drop, missing, f"pb upstream {self.slug} rollback-to {target[:12]} backup")
        for p, oid in restore.items():
            self._write(top_rel(p), self.g.read_blob(oid))
        for rel in drop:
            self._full(rel).unlink()
        changed = [self._proj(r) for r in exists + missing + drop]
        rec = self._record(f"回滚上游更新 {self.canon} 到备份 {target[:12]}，回滚前备份 {backup[:12]}", changed)
        return {"name": self.canon, "restored": len(restore), "removed": len(drop), "to": target,
                "backup": backup, "recorded": rec}


def link_public(repo, target):
    """PB-83-5：用本项目已登记的设备（pb init 过）登记公开仓，不需要官网登录。"""
    import asyncio
    from .localstore import load_config, load_or_create_key
    from .netclient import Conn
    g = Git(repo)
    try:
        cfg = load_config(g.pb_dir)
    finally:
        g.close()
    if not cfg.get("server") or not cfg.get("region"):
        return {"ok": False, "error": "这个项目还没 pb init，或先 pb login 走官网"}
    priv = load_or_create_key(g.pb_dir if cfg.get("paired") else None)

    async def go():
        conn = Conn(cfg["server"], priv)
        try:
            await conn.connect(timeout=10)
            r = await conn.request({"t": "team.link_pub", "region": cfg["region"], "name": target}, timeout=40)
            return {k: v for k, v in r.items() if k not in ("t", "id")}
        finally:
            if conn.ws is not None:
                await conn.close()
    try:
        return asyncio.run(go())
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}


def run(repo, action, target, into=None, to=None):
    try:
        s = Sync(repo, target, into)
        if action == "status":
            r = s.plan(); r.pop("_all"); return dict(r, ok=True)
        if action == "sync":
            return dict(s.sync(), ok=True)
        if action == "rollback":
            return dict(s.rollback(to), ok=True)
        return {"ok": False, "error": "bad_action"}
    except (UpstreamError, pubrepo.PubRepoError, GitError, OSError, subprocess.CalledProcessError) as e:
        return {"ok": False, "error": str(e) or type(e).__name__}
