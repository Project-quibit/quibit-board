# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""每个协作板一个沙箱（PB-96 / PBS-39）。

一个板的所有数据都在 teams/<dir_id>/ 里：团队库、库日志、这个板自己的备份。
路径只在沙箱内解析；团队库连接禁止 ATTACH / VACUUM INTO，读写不到别的板。
沙箱里只有数据，按 PB-95 只做静态分析，不运行。
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

DIR_RE = re.compile(r"[0-9a-f]{24}")
BACKUP_RE = re.compile(r"\d{8}-\d{6}\.db")


class SandboxError(Exception):
    pass


def _is_link(p: Path) -> bool:
    try:
        if p.is_symlink():
            return True
        st = os.lstat(p)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)   # Windows 目录连接（reparse point）


class Sandbox:
    def __init__(self, teams_root: str, dir_id: str):
        if not DIR_RE.fullmatch(dir_id or ""):
            raise SandboxError("bad sandbox id")
        self.root = Path(teams_root).resolve() / dir_id
        self.dir_id = dir_id

    def path(self, rel: str, mkdir: bool = False) -> str:
        """沙箱内的相对路径 → 绝对路径；越出沙箱、路径上有链接或目录连接就拒绝。"""
        rel = str(rel or "").replace("\\", "/")
        parts = rel.split("/")
        if (not rel or rel.startswith("/") or ":" in rel or any(x in ("", ".", "..") for x in parts)):
            raise SandboxError(f"path outside sandbox: {rel!r}")
        if mkdir:
            os.makedirs(self.root.joinpath(*parts[:-1]) if len(parts) > 1 else self.root, exist_ok=True)
        p = self.root
        if _is_link(p):
            raise SandboxError("sandbox root is a link")
        for x in parts:
            p = p / x
            if _is_link(p):
                raise SandboxError(f"link inside sandbox: {rel!r}")
        full = p.resolve()
        if self.root != full and self.root not in full.parents:
            raise SandboxError(f"path outside sandbox: {rel!r}")
        return str(full)

    def open_db(self, opener) -> sqlite3.Connection:
        db = opener(self.path("team.db", mkdir=True))
        confine(db)
        return db

    def backup(self, db: sqlite3.Connection, stamp: str, keep: int = 14) -> str:
        """用 sqlite 的在线备份接口写到沙箱内的 backup/<时间>.db，只留最近 keep 份。"""
        dest = self.path(f"backup/{stamp}.db", mkdir=True)
        out = sqlite3.connect(dest)
        try:
            db.backup(out)
        finally:
            out.close()
        olds = sorted(x for x in os.listdir(self.path("backup")) if BACKUP_RE.fullmatch(x))
        for x in olds[:-keep] if keep > 0 else []:
            os.unlink(self.path(f"backup/{x}"))
        return dest

    def usage(self) -> dict:
        def size(paths):
            return sum(os.path.getsize(p) for p in paths if os.path.isfile(p))
        db = [str(self.root / n) for n in ("team.db",)]
        logs = [str(self.root / n) for n in ("team.db-wal", "team.db-shm", "team.db-journal")]
        bdir = self.root / "backup"
        bk = [str(bdir / x) for x in (os.listdir(bdir) if bdir.is_dir() else [])]
        return {"dir": self.dir_id, "db": size(db), "logs": size(logs), "backup": size(bk), "backups": len(bk)}


_DENY = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH}


def _authorizer(action, arg1, arg2, dbname, source):
    # VACUUM INTO 在授权里表现为对新文件的 ATTACH，一并拒绝
    return sqlite3.SQLITE_DENY if action in _DENY else sqlite3.SQLITE_OK


def confine(db: sqlite3.Connection):
    """团队库连接只能访问它自己的那个文件。"""
    db.set_authorizer(_authorizer)
    if hasattr(db, "enable_load_extension"):
        try:
            db.enable_load_extension(False)
        except sqlite3.Error:
            pass
