# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""协调服务端存储层（PBV-2 至 PBV-10，对应 PBG-10、PBG-11、PBG-12、PBG-18、PBG-22、PBG-28）。

同步代码，单连接；由 app.py 放在唯一的数据库线程里调用，所以不需要额外加锁。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time

from . import chat, comfy, compute, image, member, pools, thesis

from pbcore import cbor, globs, privacy
from pbcore import linemap, refs as refidx, content
from .sandbox import Sandbox, confine
from pbcore.objects import ZERO32, CheckedBundle, conflict_id, file_cell, file_items, log_hash, touched_cells

# 目录库：只放跨团队必须共享的东西——设备、成员关系、团队与区域的索引（PB-47-1）
DIR_SCHEMA = """
CREATE TABLE IF NOT EXISTS org_members (
  org_id TEXT, account_id TEXT, PRIMARY KEY (org_id, account_id)
);
CREATE TABLE IF NOT EXISTS device_region(machine TEXT PRIMARY KEY, region TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS devices (
  machine_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, pubkey BLOB NOT NULL,
  name TEXT NOT NULL, created_at REAL NOT NULL, revoked_at REAL
);
CREATE INDEX IF NOT EXISTS devices_account ON devices(account_id);
CREATE TABLE IF NOT EXISTS teams (
  org_id TEXT PRIMARY KEY, dir_id TEXT NOT NULL UNIQUE, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS region_index (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
  t REAL, kind TEXT, region_id TEXT, machine_id TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS team_meta (
  org_id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS team_link_install (
  installation_id INTEGER PRIMARY KEY, org_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
  account_login TEXT NOT NULL, bound_by TEXT NOT NULL, bound_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS member_join (
  org_id TEXT NOT NULL, account_id TEXT NOT NULL, code_hash TEXT, rejoined INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (org_id, account_id)
);
CREATE TABLE IF NOT EXISTS member_left (
  org_id TEXT NOT NULL, account_id TEXT NOT NULL, code_hash TEXT, left_at REAL NOT NULL, blocked INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (org_id, account_id)
);
CREATE TABLE IF NOT EXISTS team_link_pub (
  org_id TEXT NOT NULL, name TEXT NOT NULL, url TEXT NOT NULL, head TEXT NOT NULL, updated TEXT NOT NULL,
  checked_at REAL NOT NULL, PRIMARY KEY (org_id, name)
);
CREATE TABLE IF NOT EXISTS team_links (
  org_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, state TEXT NOT NULL,
  state_hash TEXT NOT NULL, created_by TEXT NOT NULL, created_at REAL NOT NULL,
  PRIMARY KEY (org_id, kind, name)
);
CREATE TABLE IF NOT EXISTS invites (
  code_hash TEXT PRIMARY KEY, org_id TEXT NOT NULL, created_by TEXT NOT NULL,
  expires_at REAL NOT NULL, uses_left INTEGER NOT NULL
);
"""

# 团队库：每个团队一个 SQLite 文件，放在随机命名的目录里；团队之间不共享任何表（PB-47-1、PB-47-3）
SCHEMA = """
CREATE TABLE IF NOT EXISTS regions (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL, tier TEXT NOT NULL,
  epoch INTEGER NOT NULL DEFAULT 1, head_seq INTEGER NOT NULL DEFAULT 0,
  head_hash BLOB NOT NULL, salt BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS entry_numbers (
  region_id TEXT, path TEXT, prefix TEXT, next_no INTEGER,
  PRIMARY KEY (region_id, path, prefix)
);
CREATE TABLE IF NOT EXISTS machine_chain (
  region_id TEXT, machine_id TEXT, last_mseq INTEGER NOT NULL, last_hash BLOB NOT NULL,
  frozen INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (region_id, machine_id)
);
CREATE TABLE IF NOT EXISTS bundles_hot (
  region_id TEXT, seq INTEGER, epoch INTEGER, machine_id TEXT, mseq INTEGER,
  bundle_id BLOB, h BLOB, t_server REAL, t_client INTEGER, meta BLOB, steps BLOB,
  patch BLOB, sig BLOB, notes BLOB,
  PRIMARY KEY (region_id, seq), UNIQUE (region_id, machine_id, mseq)
);
CREATE INDEX IF NOT EXISTS bundles_hot_bid ON bundles_hot(bundle_id);
CREATE TABLE IF NOT EXISTS bundle_packs (
  region_id TEXT, seq_from INTEGER, seq_to INTEGER, t_from REAL, t_to REAL, blob BLOB,
  PRIMARY KEY (region_id, seq_from)
);
CREATE TABLE IF NOT EXISTS summaries (
  region_id TEXT, path TEXT, day TEXT, machine_id TEXT, steps INTEGER, "add" INTEGER,
  del INTEGER, "mod" INTEGER, intent_sample TEXT, seq_from INTEGER, seq_to INTEGER,
  PRIMARY KEY (region_id, path, day, machine_id)
);
CREATE TABLE IF NOT EXISTS cells (
  region_id TEXT, cell_id TEXT, path TEXT, kind TEXT, lines INTEGER, lang TEXT,
  last_seq INTEGER, last_machine TEXT, heat_7d INTEGER DEFAULT 0, manual_refs TEXT,
  PRIMARY KEY (region_id, cell_id)
);
CREATE INDEX IF NOT EXISTS cells_path ON cells(region_id, path);
CREATE TABLE IF NOT EXISTS cell_touch (
  region_id TEXT, cell_id TEXT, seq INTEGER, machine_id TEXT
);
CREATE INDEX IF NOT EXISTS cell_touch_idx ON cell_touch(region_id, cell_id, seq);
-- 按行判定冲突（PBG-34）：每次文件改动的改前、改后 blob 与改动块
CREATE TABLE IF NOT EXISTS line_touch (
  region_id TEXT, cell_id TEXT, seq INTEGER, machine_id TEXT, before BLOB, after BLOB, hunks TEXT
);
CREATE INDEX IF NOT EXISTS line_touch_idx ON line_touch(region_id, cell_id, seq);
CREATE TABLE IF NOT EXISTS leases (
  id TEXT PRIMARY KEY, region_id TEXT, target TEXT, path TEXT, mode TEXT,
  holder_machine TEXT, acquired_at REAL, expires_at REAL
);
CREATE INDEX IF NOT EXISTS leases_target ON leases(region_id, target);
CREATE INDEX IF NOT EXISTS leases_exp ON leases(expires_at);
CREATE TABLE IF NOT EXISTS slots (
  region_id TEXT, machine_id TEXT, state TEXT, acquired_at REAL, last_bundle_at REAL,
  PRIMARY KEY (region_id, machine_id)
);
CREATE TABLE IF NOT EXISTS slot_replace (
  id TEXT PRIMARY KEY, region_id TEXT, requester TEXT, holder TEXT, deadline REAL, state TEXT
);
CREATE TABLE IF NOT EXISTS conflicts (
  id BLOB PRIMARY KEY, region_id TEXT, cell_id TEXT, seq_early INTEGER, seq_late INTEGER,
  machine_early TEXT, assignee TEXT, state TEXT, resolved_seq INTEGER, created_at REAL
);
CREATE INDEX IF NOT EXISTS conflicts_state ON conflicts(region_id, state);
CREATE TABLE IF NOT EXISTS versions (
  region_id TEXT, no INTEGER, seq INTEGER, label TEXT, created_by TEXT, map_snapshot BLOB,
  PRIMARY KEY (region_id, no)
);
CREATE TABLE IF NOT EXISTS file_index (
  region_id TEXT, path TEXT, heads TEXT, refs TEXT, xref TEXT, PRIMARY KEY (region_id, path)
);
CREATE TABLE IF NOT EXISTS index_state (region_id TEXT PRIMARY KEY, seq INTEGER);
CREATE TABLE IF NOT EXISTS git_links (
  region_id TEXT, machine_id TEXT, commit_id TEXT, author_name TEXT, t INTEGER,
  mseq_from INTEGER, mseq_to INTEGER, files INTEGER, "add" INTEGER, del INTEGER
);
CREATE INDEX IF NOT EXISTS git_links_t ON git_links(region_id, t);
CREATE TABLE IF NOT EXISTS checkpoints (
  region_id TEXT, epoch INTEGER, seq INTEGER, hash BLOB, server_sig BLOB,
  PRIMARY KEY (region_id, epoch, seq)
);
CREATE TABLE IF NOT EXISTS audit (
  t REAL, kind TEXT, region_id TEXT, machine_id TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS probe_edges (
  region TEXT, a TEXT, b TEXT, n INTEGER, recent REAL, last_t REAL, PRIMARY KEY(region, a, b)
);
CREATE TABLE IF NOT EXISTS smoke_cache (
  region TEXT, module TEXT, latest TEXT, previous TEXT, PRIMARY KEY(region,module)
);
CREATE TABLE IF NOT EXISTS board_tasks (
  region TEXT, task TEXT, title TEXT, members TEXT, PRIMARY KEY(region,task)
);
CREATE TABLE IF NOT EXISTS areas (
  region_id TEXT, machine_id TEXT, globs TEXT NOT NULL, last_change REAL NOT NULL DEFAULT 0,
  t REAL NOT NULL, PRIMARY KEY (region_id, machine_id)
);
"""



def account_tag(account):
    """PBE-33：大屏按账号合并形象用的标记；邮箱前缀可能是 QQ 号，不能直接放进快照。"""
    import hashlib
    return hashlib.sha256(("pb-acct:" + (account or "").strip().lower()).encode()).hexdigest()[:12]

GIT_MAX = 50000   # BH-84：每个区域最多保留的提交记录

class StoreError(Exception):
    pass


def _cell_kind(cell: str) -> str:
    return {"f": "file", "s": "symbol", "m": "manual"}.get(cell[:1], "file")


def _open(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")   # WEB-45：主页进程经管理命令并发写目录库
    db.execute("PRAGMA synchronous=FULL")  # PBG-10-3：落盘后才 ack
    return db


class Store:
    """按团队分库（PB-47）：目录库放设备与成员关系，每个团队的数据在自己的库里。

    团队由服务器根据区域推导（region_index），不接受客户端传来的团队 ID。
    区域相关的查询只会落在该区域所属团队的库上，所以团队之间没有共享的表可以越权读，
    也没有跨团队的对象去重（「这个批已经存在」只在本团队内可见）。
    """

    def __init__(self, path: str, cfg: dict, signer=None):
        self.cfg = cfg
        self.signer = signer  # callable(bytes) -> sig，用于检查点
        self.memory = path == ":memory:"
        self.root = None if self.memory else os.path.join(os.path.dirname(os.path.abspath(path)), "teams")
        self.db = _open(path)          # 目录库
        self.db.executescript(DIR_SCHEMA + member.SCHEMA + pools.SCHEMA + thesis.DIR_SCHEMA)
        if "all_off_at" not in {r[1] for r in self.db.execute("PRAGMA table_info(policy)")}:   # PB-99-7
            self.db.execute("ALTER TABLE policy ADD COLUMN all_off_at REAL DEFAULT 0")
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(p2p_state)")}
        for c in ("xpub", "xsig"):   # PBT-2-1
            if c not in cols:
                self.db.execute(f"ALTER TABLE p2p_state ADD COLUMN {c} BLOB")
        if "avatar" not in {r[1] for r in self.db.execute("PRAGMA table_info(profiles)")}:   # PBE-39：完整形象
            self.db.execute("ALTER TABLE profiles ADD COLUMN avatar TEXT")
        if "kind" not in {r[1] for r in self.db.execute("PRAGMA table_info(team_meta)")}:     # PBS-60：协作板 / 学术板
            self.db.execute("ALTER TABLE team_meta ADD COLUMN kind TEXT NOT NULL DEFAULT 'collab'")
        if "nick" not in {r[1] for r in self.db.execute("PRAGMA table_info(profiles)")}:     # WEB-63：自己取的名字
            self.db.execute("ALTER TABLE profiles ADD COLUMN nick TEXT")
        # PB-85：补给以前没有形象的账号（每人各自随机）
        for (acc,) in self.db.execute("SELECT account_id FROM devices UNION SELECT account_id FROM org_members "
                                      "EXCEPT SELECT account FROM profiles WHERE hue IS NOT NULL").fetchall():
            member.ensure_look(self.db, acc)
        self.db.commit()
        self._teams: dict[str, sqlite3.Connection] = {}   # org_id -> 团队库连接

    def close(self):
        for t in self._teams.values():
            t.close()
        self._teams.clear()
        self.db.close()

    # ------------------------------------------------------------ 团队库路由

    def _team_by_org(self, org: str, create: bool = False):
        if org in self._teams:
            return self._teams[org]
        row = self.db.execute("SELECT dir_id FROM teams WHERE org_id=?", (org,)).fetchone()
        if not row:
            if not create:
                return None
            dir_id = os.urandom(12).hex()   # 目录名用随机 ID，不用团队名（PB-47-1）
            self.db.execute("INSERT INTO teams VALUES (?,?,?)", (org, dir_id, time.time()))
        else:
            dir_id = row["dir_id"]
        if self.memory:
            t = _open(":memory:")
            confine(t)
        else:
            t = Sandbox(self.root, dir_id).open_db(_open)   # PB-96：每个板一个沙箱，库连接只能碰自己的文件
        t.executescript(SCHEMA + chat.SCHEMA + thesis.SCHEMA + comfy.SCHEMA + compute.SCHEMA)
        t.execute("CREATE TABLE IF NOT EXISTS board_layout (region TEXT, key TEXT, value TEXT, account TEXT, t REAL, PRIMARY KEY(region, key))")   # PBS-46-1
        t.execute("CREATE TABLE IF NOT EXISTS board_rest (region TEXT, account TEXT, t REAL, PRIMARY KEY(region, account))")   # PBS-57-4
        chat.migrate(t)
        if 'discussion' not in {r[1] for r in t.execute("PRAGMA table_info(conflicts)")}:
            t.execute("ALTER TABLE conflicts ADD COLUMN discussion TEXT")
        cols = {r[1] for r in t.execute("PRAGMA table_info(board_tasks)")}
        for c in ("descr", "range", "poster"):        # PB-65：任务说明、范围、发布者
            if c not in cols:
                t.execute(f"ALTER TABLE board_tasks ADD COLUMN {c} TEXT")
        for c in ("state", "note", "state_by", "state_at REAL", "img", "poster_acct", "batch"):   # PBS-48：完成后的两个状态，空表示还没报完成
            if c.split()[0] not in cols:
                t.execute(f"ALTER TABLE board_tasks ADD COLUMN {c}")
        cols = {r[1] for r in t.execute("PRAGMA table_info(git_links)")}
        for c in ("repo", "parents", "subject"):      # PBS-33：往期历史
            if c not in cols:
                t.execute(f"ALTER TABLE git_links ADD COLUMN {c} TEXT")
        if "gone" not in cols:                          # PBS-58：已不在任何分支上的提交，快照不列
            t.execute("ALTER TABLE git_links ADD COLUMN gone INTEGER")
        t.execute("CREATE TABLE IF NOT EXISTS p2p_keys (machine TEXT PRIMARY KEY, network TEXT, ct BLOB, by_machine TEXT, at REAL)")   # PBS-41：只存密文
        t.execute("CREATE TABLE IF NOT EXISTS index_ver (v INTEGER)")   # PBS-32：识别规则变了就清掉索引，按新规则补建
        v = t.execute("SELECT v FROM index_ver").fetchone()
        if not v or v[0] != refidx.INDEX_VER:
            t.execute("DELETE FROM file_index"); t.execute("DELETE FROM index_state"); t.execute("DELETE FROM index_ver")
            t.execute("INSERT INTO index_ver VALUES (?)", (refidx.INDEX_VER,)); t.commit()
            Store._ref_cache.clear()
        self._teams[org] = t
        return t

    def _org_of(self, region: str):
        r = self.db.execute("SELECT org_id FROM region_index WHERE id=?", (region,)).fetchone()
        return r["org_id"] if r else None

    def _t(self, region: str):
        org = self._org_of(region)
        return self._team_by_org(org) if org else None

    def change_mark(self, region: str) -> tuple:
        """PBS-36：快照版本号的原料。本连接的写入看 total_changes，别的进程（管理命令）提交的看 data_version。"""
        t = self._t(region)
        m = (self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone()[0])
        if t is not None:
            m += (t.total_changes, t.execute("PRAGMA data_version").fetchone()[0])
        return m

    def team_db(self, region: str):
        """测试与管理命令用：区域所属团队的库连接。"""
        return self._t(region)

    def _all_teams(self) -> list:
        for r in self.db.execute("SELECT org_id FROM teams").fetchall():
            self._team_by_org(r["org_id"])
        return list(self._teams.values())

    def team_dir(self, org: str):
        r = self.db.execute("SELECT dir_id FROM teams WHERE org_id=?", (org,)).fetchone()
        return r["dir_id"] if r else None

    def sandbox(self, org: str) -> Sandbox | None:
        d = self.team_dir(org)
        return Sandbox(self.root, d) if d and self.root else None

    def sandboxes(self) -> list:
        """PBS-39-4：每个板沙箱的占用。"""
        out = []
        for r in self.db.execute("SELECT t.org_id, m.name FROM teams t LEFT JOIN team_meta m ON m.org_id=t.org_id").fetchall():
            sb = self.sandbox(r["org_id"])
            if sb:
                out.append(dict(sb.usage(), org=r["org_id"], name=r["name"] or ""))
        return out

    # ------------------------------------------------------------ 事务

    @staticmethod
    def _begin(db):
        db.execute("BEGIN IMMEDIATE")

    @staticmethod
    def _commit(db):
        db.execute("COMMIT")

    @staticmethod
    def _rollback(db):
        try:
            db.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    def shown_name(self, machine: str) -> str:
        """PBS-55：给别人看的名字，只由账号决定，不带设备名。"""
        r = self.db.execute("SELECT account_id, name FROM devices WHERE machine_id=?", (machine,)).fetchone()
        return member.show_name(self.db, r["account_id"], r["name"]) if r else "已离开的成员"

    def task_names(self, poster, members, seen, acct=None):
        """PBS-55：任务的发布者、领取者用账号自己取的名字。seen 是本次查询的缓存。acct：网页发布的任务记的账号（PBS-57-2）。"""
        if poster and poster.startswith("web:"):
            seen.setdefault(poster, member.show_name(self.db, acct) if acct else "已注销成员")
        def who(mid):
            if mid not in seen:
                seen[mid] = self.shown_name(mid)
            return seen[mid]
        return {"poster_name": who(poster) if poster else "", "members": [{**m, "name": who(m["machine"])} for m in (x if isinstance(x, dict) else {"machine": x} for x in members)]}

    def audit(self, kind, region=None, machine=None, detail=""):
        db = (self._t(region) if region else None) or self.db
        db.execute("INSERT INTO audit VALUES (?,?,?,?,?)", (time.time(), kind, region, machine, detail))

    # ------------------------------------------------------------ 设备信息（目录库，按需查，代替跨库 JOIN）

    def _dev_info(self, machines) -> dict:
        out = {}
        for m in set(machines):
            r = self.db.execute("SELECT pubkey FROM devices WHERE machine_id=?", (m,)).fetchone()
            if r:
                out[m] = (bytes(r["pubkey"]), self.shown_name(m))
        return out

    # ------------------------------------------------------------ 管理（设备、团队、区域）

    def enroll(self, pubkey: bytes, account: str, name: str) -> str:
        from pbcore.objects import machine_id_from_pub
        member.ensure_look(self.db, account)   # PB-85
        mid = machine_id_from_pub(pubkey)
        row = self.db.execute("SELECT pubkey FROM devices WHERE machine_id=?", (mid,)).fetchone()
        if row and bytes(row["pubkey"]) != pubkey:
            raise StoreError("machine id collision with a different key")
        self.db.execute(
            "INSERT INTO devices(machine_id, account_id, pubkey, name, created_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(machine_id) DO UPDATE SET account_id=excluded.account_id, name=excluded.name",
            (mid, account, pubkey, name, time.time()))
        self.audit("device.enroll", machine=mid, detail=account)
        return mid

    def revoke(self, machine: str) -> None:
        self.db.execute("UPDATE devices SET revoked_at=? WHERE machine_id=?", (time.time(), machine))
        for t in self._all_teams():
            self._begin(t)
            try:
                t.execute("DELETE FROM leases WHERE holder_machine=?", (machine,))
                t.execute("DELETE FROM slots WHERE machine_id=?", (machine,))
                self._commit(t)
            except Exception:
                self._rollback(t)
                raise
        self.audit("device.revoke", machine=machine)

    def region_create(self, region: str, org: str, tier: str) -> None:
        if tier not in self.cfg["tiers"]:
            raise StoreError(f"unknown tier {tier}")
        if self._org_of(region):
            raise StoreError(f"region {region} exists")
        t = self._team_by_org(org, create=True)
        t.execute(
            "INSERT INTO regions(id, org_id, tier, epoch, head_seq, head_hash, salt) VALUES (?,?,?,1,0,?,?)",
            (region, org, tier, ZERO32, os.urandom(16)))
        self.db.execute("INSERT INTO region_index VALUES (?,?)", (region, org))

    def member_add(self, org: str, account: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO org_members VALUES (?,?)", (org, account))

    # ------------------------------------------------------------ 网站建队与邀请码（WEB-45，PB-19-2）

    INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 去掉 0/O/1/I
    DEVICE_MAX = 10
    TEAM_MAX = {"member": 2, "premium": 10}   # PB-97：建板上限按会员等级；加入不限

    def team_limit(self, account: str, now: float | None = None) -> int:
        r = self.db.execute("SELECT role, premium FROM profiles WHERE account=?", (account,)).fetchone()
        now = time.time() if now is None else now
        high = bool(r) and (r["role"] in ("premium", "admin") or (r["premium"] or 0) > now)
        return self.TEAM_MAX["premium" if high else "member"]

    @staticmethod
    def _code_hash(code: str) -> str:
        import hashlib
        return hashlib.sha256(code.strip().upper().encode()).hexdigest()

    TEAM_KINDS = ("collab", "thesis")   # PBS-60：只用于显示，不参与权限判断

    def team_create(self, account: str, name: str, kind: str = "collab") -> dict:
        member.ensure_look(self.db, account)   # PB-85
        name = (name or "").strip()
        if not 1 <= len(name) <= 40 or any(ord(c) < 32 for c in name):
            raise StoreError("bad team name")
        if kind not in self.TEAM_KINDS:
            raise StoreError("bad team kind")
        n = self.db.execute("SELECT COUNT(*) FROM team_meta WHERE owner=?", (account,)).fetchone()[0]
        if n >= self.team_limit(account):
            raise StoreError("team limit")
        org = "t" + os.urandom(6).hex()
        region = org + "-main"
        self.region_create(region, org, "free")
        self.db.execute("INSERT INTO team_meta(org_id, name, owner, created_at, kind) VALUES (?,?,?,?,?)", (org, name, account, time.time(), kind))
        self.member_add(org, account)
        self.audit("team.create", region=region, detail=account)
        return {"org": org, "region": region, "name": name, "kind": kind}

    def is_member(self, org: str, account: str) -> bool:
        return self.db.execute("SELECT 1 FROM org_members WHERE org_id=? AND account_id=?", (org, account)).fetchone() is not None

    def invite_create(self, org: str, account: str, days: float = 7, uses: int = 10) -> dict:
        if not self.is_member(org, account):
            raise StoreError("not a member")
        code = "".join(self.INVITE_ALPHABET[b % len(self.INVITE_ALPHABET)] for b in os.urandom(10))
        exp = time.time() + days * 86400
        self.db.execute("INSERT INTO invites VALUES (?,?,?,?,?)", (self._code_hash(code), org, account, exp, uses))
        return {"code": code, "expires_at": exp, "uses": uses}

    REJOIN_WINDOW = 24 * 3600   # WEB-48-3

    def team_leave(self, org: str, account: str) -> dict:
        """WEB-48：主动退出；记下当初的邀请码，24 小时内凭它重新加入。"""
        if not self.is_member(org, account):
            raise StoreError("not a member")
        j = self.db.execute("SELECT code_hash, rejoined FROM member_join WHERE org_id=? AND account_id=?", (org, account)).fetchone()
        blocked = 1 if j and j["rejoined"] else 0   # WEB-48-5：回来过一次，再退就不能凭原码回来
        self.db.execute("DELETE FROM org_members WHERE org_id=? AND account_id=?", (org, account))
        self.db.execute("DELETE FROM member_join WHERE org_id=? AND account_id=?", (org, account))
        self.db.execute("INSERT OR REPLACE INTO member_left VALUES (?,?,?,?,?)",
                        (org, account, j["code_hash"] if j else None, time.time(), blocked))
        self.audit("team.leave", detail=account + (" (final)" if blocked else ""))
        ok = j and j["code_hash"] and not blocked
        return {"org": org, "left": True, "rejoin_until": time.time() + self.REJOIN_WINDOW if ok else None}

    def invite_redeem(self, account: str, code: str) -> dict | None:
        member.ensure_look(self.db, account)   # PB-85
        now = time.time()
        ch = self._code_hash(code or "")
        if self.db.execute("SELECT 1 FROM member_left WHERE account_id=? AND code_hash=? AND blocked=1",
                           (account, ch)).fetchone():
            return None   # WEB-48-5
        if self.db.execute("SELECT 1 FROM kicks WHERE account=? AND hash=? AND until>?",(account,ch,now)).fetchone():
            return None
        back = self.db.execute("SELECT org_id FROM member_left WHERE account_id=? AND code_hash=? AND left_at>?",
                               (account, ch, now - self.REJOIN_WINDOW)).fetchone()
        if back:   # WEB-48-3：24 小时内凭原邀请码回来，不看有效期、不扣次数
            org = back["org_id"]
            self.member_add(org, account)
            self.db.execute("INSERT OR REPLACE INTO member_join VALUES (?,?,?,1)", (org, account, ch))
            self.db.execute("DELETE FROM member_left WHERE org_id=? AND account_id=?", (org, account))
            self.audit("team.rejoin", detail=account)
            return self.team_info(org)
        self.db.execute("DELETE FROM invites WHERE expires_at<=? OR uses_left<=0", (now,))
        row = self.db.execute("SELECT org_id FROM invites WHERE code_hash=?", (self._code_hash(code or ""),)).fetchone()
        if not row:
            return None
        org = row["org_id"]
        if not self.is_member(org, account):
            self.db.execute("UPDATE invites SET uses_left=uses_left-1 WHERE code_hash=?", (self._code_hash(code),))
            self.member_add(org, account)
            self.db.execute("INSERT OR REPLACE INTO member_join VALUES (?,?,?,0)", (org, account, self._code_hash(code)))
            self.db.execute("DELETE FROM member_left WHERE org_id=? AND account_id=?", (org, account))
            self.audit("team.join", detail=account)
        return self.team_info(org)

    def content_policy(self,region):
        p=member.policy(self.db,self._org_of(region))
        return p["mode"],json.loads(p["manual"])

    def team_info(self, org: str) -> dict:
        m = self.db.execute("SELECT name, kind FROM team_meta WHERE org_id=?", (org,)).fetchone()
        n = self.db.execute("SELECT COUNT(*) FROM org_members WHERE org_id=?", (org,)).fetchone()[0]
        regs = [r["id"] for r in self.db.execute("SELECT id FROM region_index WHERE org_id=? ORDER BY id", (org,))]
        links = [dict(kind=r["kind"], name=r["name"], state=r["state"]) for r in
                 self.db.execute("SELECT kind, name, state FROM team_links WHERE org_id=? AND kind!='any' ORDER BY rowid", (org,))]
        pub = {r["name"]: r for r in self.db.execute("SELECT * FROM team_link_pub WHERE org_id=?", (org,))}
        for l in links:   # PB-83
            if l["kind"] == "pub" and l["name"] in pub:
                r = pub[l["name"]]
                l.update(url=r["url"], head=r["head"], updated=r["updated"], checked_at=r["checked_at"])
        return {"org": org, "name": m["name"] if m else org, "kind": m["kind"] if m else "collab", "members": n, "regions": regs, "links": links}

    LINK_RE = {"repo": r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}", "org": r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"}

    def team_link(self, org: str, account: str, kind: str, name: str) -> dict:
        """PBS-26：只记录待验证的关联，等 GitHub 安装回调核对（TD-12,18,22,55,1,001）。"""
        import hashlib, re as _re
        if not self.is_member(org, account):
            raise StoreError("not a member")
        if kind == "any":   # WEB-50-1：一键关联，装完再看装在哪里
            name = "*"
        elif kind not in self.LINK_RE or not _re.fullmatch(self.LINK_RE[kind], name or "") or name.endswith(".git"):
            raise StoreError("bad link")
        n = self.db.execute("SELECT COUNT(*) FROM team_links WHERE org_id=?", (org,)).fetchone()[0]
        old = self.db.execute("SELECT state FROM team_links WHERE org_id=? AND kind=? AND lower(name)=lower(?)", (org, kind, name)).fetchone()
        if not old and n >= 20:
            raise StoreError("link limit")
        state = os.urandom(16).hex()
        sh = hashlib.sha256(state.encode()).hexdigest()
        if old:
            self.db.execute("UPDATE team_links SET state_hash=?, created_by=?, created_at=? WHERE org_id=? AND kind=? AND lower(name)=lower(?)",
                            (sh, account, time.time(), org, kind, name))
        else:
            self.db.execute("INSERT INTO team_links VALUES (?,?,?,?,?,?,?)", (org, kind, name, "pending", sh, account, time.time()))
        self.audit("team.link", detail=f"{account} {kind}:{name}")
        return {"kind": kind, "name": name, "state": old["state"] if old else "pending", "link_state": state}

    def team_link_pub(self, org: str, account: str, info: dict) -> dict:
        """PB-83：公开仓已由 pubrepo.check 核对过，直接记为已关联；重复关联即刷新。"""
        if not self.is_member(org, account):
            raise StoreError("not a member")
        name = info["name"]
        old = self.db.execute("SELECT 1 FROM team_links WHERE org_id=? AND kind='pub' AND name=?", (org, name)).fetchone()
        n = self.db.execute("SELECT COUNT(*) FROM team_links WHERE org_id=?", (org,)).fetchone()[0]
        if not old and n >= 20:
            raise StoreError("link limit")
        now = time.time()
        if not old:
            self.db.execute("INSERT INTO team_links VALUES (?,?,?,?,?,?,?)", (org, "pub", name, "linked", "", account, now))
        self.db.execute("INSERT OR REPLACE INTO team_link_pub VALUES (?,?,?,?,?,?)",
                        (org, name, info["url"], info["head"], info["updated"], now))
        self.audit("team.link", detail=f"{account} pub:{name}")
        return {"kind": "pub", "name": name, "state": "linked", "url": info["url"], "head": info["head"],
                "updated": info["updated"], "link_state": ""}

    LINK_STATE_TTL = 3600   # PBS-26-5

    def link_by_state(self, state: str, account: str) -> dict:
        import hashlib
        if state:
            sh = hashlib.sha256(state.encode()).hexdigest()
            r = self.db.execute("SELECT org_id, kind, name, created_at FROM team_links WHERE state_hash=?", (sh,)).fetchone()
        else:   # GitHub 没把 state 带回来时：用本账号 1 小时内最近一次发起、尚未关联的那条
            r = self.db.execute("SELECT org_id, kind, name, created_at FROM team_links WHERE created_by=? AND state='pending' "
                                "AND state_hash NOT LIKE 'used:%' ORDER BY created_at DESC LIMIT 1", (account,)).fetchone()
        if not r or time.time() - r["created_at"] > self.LINK_STATE_TTL:
            raise StoreError("link state invalid")
        if not self.is_member(r["org_id"], account):
            raise StoreError("not a member")
        return {"org": r["org_id"], "kind": r["kind"], "name": r["name"]}

    def link_bind_many(self, org: str, targets: list, installation_id: int, login: str, account: str) -> dict:
        """WEB-50-1：一键关联核对后，把安装覆盖的组织或仓库逐条记为已关联，去掉占位的 any 行。"""
        b = self.db.execute("SELECT org_id FROM team_link_install WHERE installation_id=?", (int(installation_id),)).fetchone()
        if b and b["org_id"] != org:
            raise StoreError("installation in use")
        kind0, name0 = targets[0]
        if not b:
            self.db.execute("INSERT INTO team_link_install VALUES (?,?,?,?,?,?,?)",
                            (int(installation_id), org, kind0, name0, login, account, time.time()))
        for kind, name in targets:
            self.db.execute("INSERT INTO team_links VALUES (?,?,?,?,?,?,?) ON CONFLICT(org_id, kind, name) DO UPDATE SET state='linked'",
                            (org, kind, name, "linked", "used:" + os.urandom(8).hex(), account, time.time()))
        self.db.execute("DELETE FROM team_links WHERE org_id=? AND kind='any'", (org,))
        self.audit("team.link.bind", detail=f"{account} {len(targets)} targets inst={int(installation_id)}")
        names = ", ".join(n for _, n in targets[:3]) + (f" 等 {len(targets)} 项" if len(targets) > 3 else "")
        return {"org": org, "kind": kind0, "name": names, "state": "linked", "team": self.team_info(org)["name"]}

    def link_bind(self, org: str, kind: str, name: str, installation_id: int, login: str, account: str) -> dict:
        """核对通过后绑定；一个安装只能绑定一个团队（PBS-14-3）。state 用过即作废。"""
        b = self.db.execute("SELECT org_id FROM team_link_install WHERE installation_id=?", (int(installation_id),)).fetchone()
        if b and b["org_id"] != org:
            raise StoreError("installation in use")
        if not b:
            self.db.execute("INSERT INTO team_link_install VALUES (?,?,?,?,?,?,?)",
                            (int(installation_id), org, kind, name, login, account, time.time()))
        self.db.execute("UPDATE team_links SET state='linked', state_hash=? WHERE org_id=? AND kind=? AND name=?",
                        ("used:" + os.urandom(8).hex(), org, kind, name))
        self.audit("team.link.bind", detail=f"{account} {kind}:{name} inst={int(installation_id)}")
        return {"org": org, "kind": kind, "name": name, "state": "linked", "team": self.team_info(org)["name"]}

    def teams_of(self, account: str) -> list:
        orgs = [r["org_id"] for r in self.db.execute("SELECT org_id FROM org_members WHERE account_id=? ORDER BY org_id", (account,))]
        return [dict(self.team_info(o), **member.view(self.db,o,account)) for o in orgs]

    def board_snapshot(self, region: str, online: set, now: float | None = None) -> dict | None:
        """PB-68 / PBV-16 第一版：大屏只拿原始数据，状态由浏览器推导。"""
        now = time.time() if now is None else now
        t = self._t(region)
        org = self._org_of(region)
        if t is None:
            return None
        accounts = [r["account_id"] for r in self.db.execute("SELECT account_id FROM org_members WHERE org_id=?", (org,))]
        devs = []
        for a in accounts:
            devs += self.db.execute("SELECT machine_id, account_id, name FROM devices WHERE account_id=? AND revoked_at IS NULL",
                                    (a,)).fetchall()
        members = []
        for d in devs:
            mid = d["machine_id"]
            if self.scope(mid) not in (None,region):
                continue
            last = t.execute("SELECT seq, t_server, steps FROM bundles_hot WHERE region_id=? AND machine_id=? ORDER BY seq DESC LIMIT 1",
                             (region, mid)).fetchone()
            files, intent, add, dele, last_t, seq = [], "", 0, 0, 0.0, 0
            if last:
                last_t, seq = last["t_server"], last["seq"]
                for st in cbor.loads(last["steps"], canonical=False) or []:
                    if isinstance(st, (bytes, bytearray)):   # 每一步是单独编码的 CBOR
                        try:
                            st = cbor.loads(bytes(st), canonical=False)
                        except Exception:
                            continue
                    if isinstance(st, dict):
                        intent = st.get("intent") or intent
                        for f in st.get("files") or []:
                            if isinstance(f, dict) and isinstance(f.get("path"), str):
                                if f["path"] not in files:
                                    files.append(f["path"])
                                add += int(f.get("add") or 0); dele += int(f.get("del") or 0)
            ar = t.execute("SELECT globs, t FROM areas WHERE region_id=? AND machine_id=?", (region, mid)).fetchone()
            sl = t.execute("SELECT acquired_at, last_bundle_at FROM slots WHERE region_id=? AND machine_id=?", (region, mid)).fetchone()
            ls = t.execute("SELECT path, acquired_at FROM leases WHERE region_id=? AND holder_machine=? AND expires_at>?",
                           (region, mid, now)).fetchall()
            acts = [last_t, ar["t"] if ar else 0, sl["last_bundle_at"] or 0 if sl else 0] + [x["acquired_at"] for x in ls]
            look = self.db.execute("SELECT hue,style,avatar FROM profiles WHERE account=?",(d["account_id"],)).fetchone()
            look = dict(look) if look else None
            if look:
                look["avatar"] = json.loads(look["avatar"]) if look.get("avatar") else None   # PBE-39
            members.append({"appearance": look,"id": mid, "name": self.shown_name(mid), "account": account_tag(d["account_id"]),   # PBE-33：不可逆标记，不露邮箱前缀
                            "online": mid in online, "last_action": max(acts) or None,
                            "area": json.loads(ar["globs"]) if ar else [], "slot": bool(sl),
                            "leases": [x["path"] for x in ls][:32], "files": files[:32],
                            "intent": privacy.scrub_text(intent, 200), "add": add, "del": dele, "seq": seq})
        names = {}
        tasks = [dict(id=x[0], title=x[1], **self.task_names(x[5], json.loads(x[2]), names, x[9]), desc=x[3] or "", range=json.loads(x[4] or "[]"), poster=x[5],
                      state=self.task_state(x[6], json.loads(x[2])), note=x[7] or "",
                      files=image.info(self, region, json.loads(x[8] or "[]")), batch=x[10] or "")   # PBS-56-3、PBS-59
                 for x in t.execute("SELECT task, title, members, descr, range, poster, state, note, img, poster_acct, batch FROM board_tasks WHERE region=? "
                                    "AND (state IS NULL OR state!='verified' OR rowid IN (SELECT rowid FROM board_tasks "
                                    "WHERE region=? AND state='verified' ORDER BY state_at DESC LIMIT 50)) ORDER BY rowid",
                                    (region, region))]                                     # PBS-48-4
        conf = [{"path": (t.execute("SELECT path FROM cells WHERE region_id=? AND cell_id=?", (region, c["cell_id"])).fetchone() or {"path": ""})["path"],
                 "early": c["machine_early"], "assignee": c["assignee"], "state": c["state"]}
                for c in t.execute("SELECT cell_id, machine_early, assignee, state FROM conflicts WHERE region_id=? AND state!='closed' "
                                   "ORDER BY created_at DESC LIMIT 50", (region,))]
        paths = [r["path"] for r in t.execute("SELECT path FROM cells WHERE region_id=? AND kind='file' ORDER BY path LIMIT 10000", (region,))]
        commits = [dict(id=r["commit_id"], machine=r["machine_id"], author=r["author_name"], t=r["t"], files=r["files"],
                        repo=r["repo"] or "", parents=json.loads(r["parents"] or "[]"), subject=r["subject"] or "",
                        **{"add": r["add"], "del": r["del"]})
                   for r in t.execute('SELECT commit_id, machine_id, author_name, t, files, "add", del, repo, parents, subject FROM git_links '
                                      "WHERE region_id=? AND gone IS NULL ORDER BY t DESC LIMIT 300", (region,))]
        reg = t.execute("SELECT head_seq FROM regions WHERE id=?", (region,)).fetchone()
        view = self._index_view(t, region, paths, reg["head_seq"] if reg else 0)   # PBS-32
        view = {**view, "probe": self._probe_view(t, region, paths, now)}   # PBS-35
        gift = self.db.execute("SELECT account,amount,at FROM journal WHERE org=? AND kind='contribute' ORDER BY rowid DESC LIMIT 1",(org,)).fetchone()
        # ----2026-12-18 23:59 大屏按模块同步冒烟摘要 BH-80s
        smoke = {}
        for module,latest,previous in t.execute("SELECT module,latest,previous FROM smoke_cache WHERE region=?",(region,)):
            smoke[module]=[{k:v for k,v in json.loads(raw).items() if k in ("script","result","ms","time")}
                           for raw in (latest,previous) if raw]
        # ----2026-12-18 23:59 大屏按模块同步冒烟摘要 BH-80e
        sh = member.self_host_state(self.db, org)   # PB-99-7
        sh["history"] = bool(reg and reg["head_seq"])
        layout = {r[0]: r[1] for r in t.execute("SELECT key, value FROM board_layout WHERE region=?", (region,))}   # PBS-46-1
        rest = [account_tag(r[0]) for r in t.execute("SELECT account FROM board_rest WHERE region=? AND t>? ORDER BY account", (region, now - self.REST_MAX))]   # PBS-57-4
        return {"rest": rest, "layout": layout, "chat": chat.snapshot(self, region, account_tag, now), "self_host": sh, "smoke":smoke,"pool_until": pools.advance(self.db,region), "gift": [member.show_name(self.db, gift[0]),gift[1],gift[2]] if gift else None,"schema": "pbb.1", "region": region, "t": now, "head": reg["head_seq"] if reg else 0,
                "members": members, "tasks": tasks, "conflicts": conf, "paths": paths, "commits": commits, **view}

    REST_MAX = 12 * 3600                               # PB-114-1：忘了拖出来，12 小时后自动结束

    def rest_set(self, region: str, account: str, on: bool, now: float | None = None) -> dict:
        """PBS-57-4：本人在大屏上去休息或回来。"""
        if not account or not self.can_access(account, region):
            return {"ok": False, "error": "not_member"}
        t = self._t(region)
        if on:
            t.execute("INSERT OR REPLACE INTO board_rest VALUES (?,?,?)", (region, account, time.time() if now is None else now))
        else:
            t.execute("DELETE FROM board_rest WHERE region=? AND account=?", (region, account))
        return {"ok": True}

    def task_web(self, region: str, account: str, m: dict) -> dict:
        """PBS-57-2：本人在大屏上新建任务。编号由这里生成，账号来自登录会话。"""
        if not account or not self.can_access(account, region):
            return {"ok": False, "error": "not_member"}
        if self.self_host(region)["effective"]:
            return {"ok": False, "error": "self_host"}
        if not isinstance(m.get("title"), str) or not m["title"].strip():
            return {"ok": False, "error": "title_required"}
        task = "pb-" + secrets.token_hex(3)
        req = {"t": "task.update", "action": "publish", "task": task, "range": m.get("range") or None,
               **{k: m.get(k) for k in ("title", "desc", "img")}}
        r = self.collab(region, "web:" + account_tag(account), req, acct=account)
        return r if r["ok"] or r["error"] != "invalid_action" else {"ok": False, "error": "retry"}

    LAYOUT_VALUES = {"subs": ("auto", "dir", "refs", "none")}

    def layout_set(self, region: str, account: str, key: str, value: str, now: float | None = None) -> dict:
        """PBS-46-1：板的布局数据（现在只有子模块划分），成员才能改，全板共用。"""
        if not account or not self.can_access(account, region):
            return {"ok": False, "error": "not_member"}
        kind, _, mod = key.partition(":") if isinstance(key, str) else ("", "", "")
        if kind not in self.LAYOUT_VALUES or not 1 <= len(mod) <= 200 or value not in self.LAYOUT_VALUES[kind]:
            return {"ok": False, "error": "bad_layout"}
        t = self._t(region)
        if value == "auto":
            t.execute("DELETE FROM board_layout WHERE region=? AND key=?", (region, key))
        elif t.execute("SELECT COUNT(*) FROM board_layout WHERE region=?", (region,)).fetchone()[0] >= 500 and \
                not t.execute("SELECT 1 FROM board_layout WHERE region=? AND key=?", (region, key)).fetchone():
            return {"ok": False, "error": "too_many"}
        else:
            t.execute("INSERT OR REPLACE INTO board_layout VALUES (?,?,?,?,?)", (region, key, value, account, time.time() if now is None else now))
        t.commit()
        return {"ok": True}

    # ---------------------------------------------------------------- 点对点协作（PB-99、PBS-41）

    def self_host(self, region: str) -> dict:
        return member.self_host_state(self.db, self._org_of(region))

    def p2p_state(self, region: str, machine: str, off: bool, now: float | None = None, xpub=None, xsig=None) -> dict:
        org = self._org_of(region)
        member.p2p_report(self.db, org, machine, off, time.time() if now is None else now, xpub, xsig)
        return {"ok": True, **member.self_host_state(self.db, org)}

    def p2p_offs(self, region: str, machines: list) -> dict:
        org = self._org_of(region)
        rows = {r[0]: bool(r[1]) for r in self.db.execute("SELECT machine, server_off FROM p2p_state WHERE org=?", (org,))}
        return {m: rows.get(m, False) for m in machines}

    def p2p_data(self, region: str) -> None:
        member.p2p_data(self.db, self._org_of(region))

    def _board_devices(self, region: str) -> dict:
        org = self._org_of(region)
        rows = self.db.execute("SELECT d.machine_id, d.pubkey FROM devices d JOIN org_members m ON m.account_id=d.account_id "
                               "WHERE m.org_id=? AND d.revoked_at IS NULL", (org,)).fetchall()
        return {r["machine_id"]: bytes(r["pubkey"]) for r in rows if self.scope(r["machine_id"]) in (None, region)}

    def p2p_key_put(self, region: str, machine: str, network: str, wraps: list, now: float | None = None) -> dict:
        """PBS-41-1：网络密钥由设备生成，这里只存给每台设备的密文。"""
        if not isinstance(network, str) or not 8 <= len(network) <= 64 or not network.isalnum():
            raise StoreError("bad network")
        devs = self._board_devices(region)
        t = self._t(region)
        now = time.time() if now is None else now
        cur = t.execute("SELECT network FROM p2p_keys LIMIT 1").fetchone()
        rekey = bool(cur and cur["network"] != network)
        if rekey:   # 换了网络（轮换）：旧密文全部作废
            t.execute("DELETE FROM p2p_keys")
        n = 0
        for w in wraps[:256]:
            dev, ct = w.get("dev"), w.get("ct")
            if dev in devs and isinstance(ct, (bytes, bytearray)) and 0 < len(ct) <= 512:
                t.execute("INSERT OR REPLACE INTO p2p_keys VALUES (?,?,?,?,?)", (dev, network, bytes(ct), machine, now))
                n += 1
        t.commit()
        return {"ok": True, "stored": n, "rekey": rekey}

    def p2p_key_get(self, region: str, machine: str) -> dict:
        t = self._t(region)
        r = t.execute("SELECT network, ct, by_machine FROM p2p_keys WHERE machine=?", (machine,)).fetchone()
        devs = self._board_devices(region)
        org = self._org_of(region)
        xs = {x[0]: (x[1], x[2]) for x in self.db.execute("SELECT machine, xpub, xsig FROM p2p_state WHERE org=?", (org,))}
        return {"ok": True, "network": r["network"] if r else None, "ct": bytes(r["ct"]) if r else None,
                "by": r["by_machine"] if r else None, "any": t.execute("SELECT 1 FROM p2p_keys LIMIT 1").fetchone() is not None,
                "have": [x[0] for x in t.execute("SELECT machine FROM p2p_keys")],
                "devices": [{"machine": m, "pub": p, "name": self.shown_name(m), "xpub": xs.get(m, (None, None))[0], "xsig": xs.get(m, (None, None))[1]}
                            for m, p in sorted(devs.items())], **self.self_host(region)}

    def enroll_web(self, pubkey: bytes, account: str, name: str) -> str:
        if len(pubkey) != 32:
            raise StoreError("bad pubkey")
        name = (name or "").strip()
        if not 1 <= len(name) <= 40 or any(ord(c) < 32 for c in name):
            raise StoreError("bad device name")
        from pbcore.objects import machine_id_from_pub
        row = self.device(machine_id_from_pub(pubkey))
        if row and row["account_id"] != account:
            raise StoreError("device belongs to another account")
        n = self.db.execute("SELECT COUNT(*) FROM devices WHERE account_id=? AND revoked_at IS NULL", (account,)).fetchone()[0]
        if not row and n >= self.DEVICE_MAX:
            raise StoreError("device limit")
        return self.enroll(pubkey, account, name)

    def pair(self, account,region,payload):
        from pbcore import objects as obj
        if not self.can_access(account,region):
            raise StoreError("not a member")
        request,pub,sig=payload.split(".")
        pk=bytes.fromhex(pub)
        if len(pk)!=32 or not obj.verify(pk,bytes.fromhex(sig),f"quibit-pair-v1:{region}:{request}".encode()):
            raise StoreError("invalid signature")
        mid=obj.machine_id_from_pub(pk)
        old=self.device(mid)
        if old and (old["revoked_at"] is not None or old["account_id"]!=account or self.scope(mid)!=region):
            raise StoreError("device unavailable")
        self.enroll_web(pk,account,"pb-"+mid[:7])
        self.db.execute("INSERT OR IGNORE INTO device_region VALUES(?,?)",(mid,region))
        return {"machine":mid}

    def scope(self,machine):
        row=self.db.execute("SELECT region FROM device_region WHERE machine=?",(machine,)).fetchone()
        return row[0] if row else None

    def device(self, machine: str):
        return self.db.execute("SELECT * FROM devices WHERE machine_id=?", (machine,)).fetchone()

    def region(self, region: str):
        t = self._t(region)
        r = t.execute("SELECT * FROM regions WHERE id=?", (region,)).fetchone() if t else None
        return dict(r,tier=member.tier(self.db,r["org_id"],r["tier"])) if r else None

    def regions_for_account(self, account: str) -> list:
        out = []
        for m in self.db.execute("SELECT org_id FROM org_members WHERE account_id=? ORDER BY org_id", (account,)):
            t = self._team_by_org(m["org_id"])
            if t:
                out += t.execute("SELECT * FROM regions ORDER BY id").fetchall()
        return sorted(out, key=lambda r: r["id"])

    def can_access(self, account: str, region: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM region_index r JOIN org_members m ON m.org_id=r.org_id WHERE m.account_id=? AND r.id=?",
            (account, region)).fetchone() is not None

    def bundle_count(self, region: str) -> int:
        t = self._t(region)
        return t.execute("SELECT COUNT(*) c FROM bundles_hot WHERE region_id=?", (region,)).fetchone()["c"] if t else 0

    def git_links_for(self, region: str, commit: str) -> list:
        t = self._t(region)
        return t.execute("SELECT * FROM git_links WHERE region_id=? AND commit_id=?", (region, commit)).fetchall() if t else []

    # ------------------------------------------------------------ 批日志

    def find_bundle(self, region: str, bid: bytes):
        r = self._t(region).execute("SELECT seq, h FROM bundles_hot WHERE region_id=? AND bundle_id=?",
                                    (region, bid)).fetchone()
        return (r["seq"], bytes(r["h"])) if r else None

    def chain_state(self, region: str, machine: str) -> dict:
        r = self._t(region).execute("SELECT * FROM machine_chain WHERE region_id=? AND machine_id=?",
                                    (region, machine)).fetchone()
        if not r:
            return {"mseq": 0, "hash": ZERO32, "frozen": False}
        return {"mseq": r["last_mseq"], "hash": bytes(r["last_hash"]), "frozen": bool(r["frozen"])}

    def chains(self, region: str) -> dict:
        """每台设备在这份日志里的最大 mseq（PBS-42-2）。"""
        return {r["machine_id"]: r["last_mseq"] for r in self._t(region).execute(
            "SELECT machine_id, last_mseq FROM machine_chain WHERE region_id=?", (region,))}

    def start_for(self, region: str, have: dict):
        """PBT-7-4：第一次连这份日志的设备报自己每台设备收到第几批，从它缺的第一批开始补。返回 (seq, 日志哈希)。"""
        prev = (0, ZERO32)
        for r in self._t(region).execute("SELECT seq, machine_id, mseq, h FROM bundles_hot WHERE region_id=? ORDER BY seq", (region,)):
            n = have.get(r["machine_id"], 0)
            if not isinstance(n, int) or r["mseq"] > n:
                break
            prev = (r["seq"], bytes(r["h"]))
        return prev

    def host_setup(self, region: str, devices: list, mode: str, manual: list) -> None:
        """PBT-7：主持本机的库只登记本板设备；名单里没有的设备不能再连。"""
        if not self._org_of(region):
            self.region_create(region, "host", "free")
        self.member_add("host", "member")
        keep = set()
        for d in devices:
            keep.add(self.enroll(bytes(d["pub"]), "member", d.get("name") or d["machine"][:8]))
        for r in self.db.execute("SELECT machine_id, account_id FROM devices").fetchall():
            if r["account_id"] == "member" and r["machine_id"] not in keep:
                self.db.execute("UPDATE devices SET account_id='gone' WHERE machine_id=?", (r["machine_id"],))
        member.policy(self.db, "host")
        self.db.execute("UPDATE policy SET mode=?, manual=? WHERE org='host'", (mode, json.dumps(list(manual))))

    def host_author(self, region: str, pk: bytes, name: str, now: float) -> str:
        """灌进组内日志的批的作者。已离开本板的设备只留名字，不能连。"""
        from pbcore.objects import machine_id_from_pub
        mid = machine_id_from_pub(pk)
        if self.device(mid) is None:
            self.enroll(pk, "gone", name or mid[:8])
        self.slot_acquire(region, mid, None, now)
        return mid

    def machine_rows(self, region: str, machine: str, mseq: int, limit: int = 500) -> list:
        return self._pushes(self._t(region).execute(
            "SELECT * FROM bundles_hot WHERE region_id=? AND machine_id=? AND mseq>=? ORDER BY mseq LIMIT ?",
            (region, machine, mseq, limit)).fetchall())

    def hash_at(self, region: str, seq: int):
        if seq == 0:
            return ZERO32
        r = self._t(region).execute("SELECT h FROM bundles_hot WHERE region_id=? AND seq=?", (region, seq)).fetchone()
        return bytes(r["h"]) if r else None

    def _freeze(self, region, machine, why):
        self._t(region).execute(
            "INSERT INTO machine_chain(region_id, machine_id, last_mseq, last_hash, frozen) VALUES (?,?,0,?,1) "
            "ON CONFLICT(region_id, machine_id) DO UPDATE SET frozen=1", (region, machine, ZERO32))
        self.audit("chain.fork_freeze", region, machine, why)

    def accept_batch(self, items: list, now: float) -> list:
        """组提交（PBG-10-3）：每个团队库一个事务，依次校验链、分配 seq、写入。

        items: [{"region", "machine", "cb": CheckedBundle}]
        返回与 items 等长的结果列表。
        """
        results = [None] * len(items)
        groups: dict[int, tuple] = {}
        for i, it in enumerate(items):
            t = self._t(it["region"])
            if t is None:
                results[i] = {"status": "nack", "reason": "no_region"}
                continue
            groups.setdefault(id(t), (t, []))[1].append(i)
        for t, idx in groups.values():
            self._begin(t)
            try:
                for i in idx:
                    it = items[i]
                    results[i] = self._accept_one(t, it["region"], it["machine"], it["cb"], now,
                                                  rebase=bool(it.get("rebase")), open_chain=bool(it.get("open_chain")),
                                                  mute=it.get("mute"))
                self._commit(t)
            except Exception:
                self._rollback(t)
                raise
        return results

    @staticmethod
    def _base_by_blob(db, region: str, cell: str, items: list) -> int:
        """PBS-42-5：批里的 base_seq 可能是另一份日志的序号。改按内容找：作者改之前看到的那一版在本日志里是第几批写出来的。"""
        before = items[0]["before"]
        q = "after IS NULL" if before is None else "after=?"
        r = db.execute(f"SELECT MAX(seq) s FROM line_touch WHERE region_id=? AND cell_id=? AND {q}",
                       (region, cell) if before is None else (region, cell, before)).fetchone()
        return r["s"] or 0

    def _accept_one(self, db, region: str, machine: str, cb: CheckedBundle, now: float, rebase: bool = False,
                    open_chain: bool = False, mute=None) -> dict:
        """mute(设备)：和这台设备撞行时只记附注、不开冲突单，由另一边的协调者开（PBS-42-7）。"""
        dup = self.find_bundle(region, cb.bid)
        if dup:  # PBG-18-1 幂等：重发直接回原 seq
            return {"status": "dup", "seq": dup[0], "h": dup[1]}
        ch = self.chain_state(region, machine)
        if ch["frozen"]:
            return {"status": "nack", "reason": "frozen"}
        slot = db.execute("SELECT 1 FROM slots WHERE region_id=? AND machine_id=?", (region, machine)).fetchone()
        if not slot:
            return {"status": "nack", "reason": "no_slot"}
        mseq, prev = cb.meta["mseq"], cb.meta["prev"]
        if mseq <= ch["mseq"]:
            # 同一个 mseq 出现两个不同哈希：分叉（PBG-18-2）
            self._freeze(region, machine, f"mseq {mseq} reused")
            return {"status": "nack", "reason": "fork", "expect": ch["mseq"] + 1}
        fresh = open_chain and ch["mseq"] == 0   # 组内日志：别人补来的批可以从中间开始（PB-99-13）
        if mseq > ch["mseq"] + 1 and not fresh:
            return {"status": "nack", "reason": "gap", "expect": ch["mseq"] + 1}
        if prev != ch["hash"] and not fresh:
            self._freeze(region, machine, f"prev mismatch at mseq {mseq}")
            return {"status": "nack", "reason": "fork", "expect": ch["mseq"] + 1}

        reg = self.region(region)
        seq = reg["head_seq"] + 1
        h = log_hash(bytes(reg["head_hash"]), seq, cb.bid)
        base_seq = cb.meta.get("base_seq", 0) if isinstance(cb.meta.get("base_seq"), int) else 0

        # 并发判定（PBG-10-5）与越租判定（PBG-11-2）
        cells = touched_cells(cb.step_objs)
        concurrent, over_lease, conflicts = [], [], []
        others = db.execute(
            "SELECT * FROM leases WHERE region_id=? AND holder_machine<>? AND mode='exclusive' AND expires_at>?",
            (region, machine, now)).fetchall()
        fitems = file_items(cb.step_objs)
        for cell, path in cells:
            if rebase:   # 手册条目格没有内容哈希可对，按没撞处理
                base_seq = self._base_by_blob(db, region, cell, fitems[cell]) if cell in fitems else reg["head_seq"]
            r = db.execute(
                "SELECT seq, machine_id FROM cell_touch WHERE region_id=? AND cell_id=? AND seq>? AND machine_id<>? "
                "ORDER BY seq DESC LIMIT 1", (region, cell, base_seq, machine)).fetchone()
            lines = None
            if r and cell in fitems:
                # ----2026-12-18 16:20 只有改到同一行才算冲突，同一文件的不同行自动合并 PBG-34s
                hit = self._line_clash(db, region, cell, base_seq, machine, fitems[cell])
                if hit is None:
                    r = None
                else:
                    r, lines = hit
                # ----2026-12-18 16:20 只有改到同一行才算冲突，同一文件的不同行自动合并 PBG-34e
            if r:
                concurrent.append([cell, r["seq"]])
            if r and not (mute and mute(r["machine_id"])):
                cid = conflict_id(region, cell, r["seq"], seq)
                db.execute(
                    "INSERT OR IGNORE INTO conflicts VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                    (cid, region, cell, r["seq"], seq, r["machine_id"], machine, "open", None, now))
                c = {"id": cid, "cell": cell, "path": path, "seq_early": r["seq"],
                     "seq_late": seq, "machine_early": r["machine_id"], "assignee": machine}
                if lines:
                    c["lines"] = lines
                conflicts.append(c)
            for L in others:
                tgt = L["target"]
                hit = tgt == cell or (tgt.startswith("g:") and globs.match(tgt[2:], path))
                if hit:
                    over_lease.append([cell, L["holder_machine"], L["id"]])
        # PBG-33-3：只差大小写的两条路径在 Windows / mac 上是同一个文件，报警不合并
        # PBG-33-4：改名时本机持有的租约跟到新路径；别人持有旧路径的租约就记一条提醒
        case_clash, renamed = [], []
        for st in cb.step_objs:
            for f in (st.get("files") or []) if isinstance(st, dict) else []:
                if not isinstance(f, dict) or not isinstance(f.get("path"), str) or f.get("op") == "B":
                    continue
                r2 = db.execute("SELECT path FROM cells WHERE region_id=? AND lower(path)=lower(?) AND path<>? LIMIT 1",
                                (region, f["path"], f["path"])).fetchone()
                if r2:
                    case_clash.append([f["path"], r2["path"]])
                src = f.get("from")
                if f.get("op") == "R" and isinstance(src, str):
                    oc, nc = file_cell(src), file_cell(f["path"])
                    db.execute("UPDATE leases SET target=?, path=? WHERE region_id=? AND target=? AND holder_machine=?",
                               (nc, f["path"], region, oc, machine))
                    held = db.execute("SELECT holder_machine FROM leases WHERE region_id=? AND target=? AND expires_at>?",
                                      (region, oc, now)).fetchall()
                    renamed.append([src, f["path"]] + [h["holder_machine"] for h in held][:4])
        notes = {}
        if case_clash:
            notes["case_clash"] = case_clash[:16]
        if renamed:
            notes["renamed"] = renamed[:16]
        if concurrent:
            notes["concurrent"] = concurrent
        if over_lease:
            notes["over_lease"] = over_lease
        notes_b = cbor.dumps(notes)
        steps_b = cbor.dumps(cb.steps)
        db.execute(
            "INSERT INTO bundles_hot VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (region, seq, reg["epoch"], machine, mseq, cb.bid, h, now,
             cb.meta.get("t_client", 0) if isinstance(cb.meta.get("t_client"), int) else 0,
             cb.meta_bytes, steps_b, cb.patch, cb.sig, notes_b))
        db.execute("UPDATE regions SET head_seq=?, head_hash=? WHERE id=?", (seq, h, region))
        self._index_patch(db, region, cb.patch, seq)   # PBS-32
        db.execute(
            "INSERT INTO machine_chain(region_id, machine_id, last_mseq, last_hash, frozen) VALUES (?,?,?,?,0) "
            "ON CONFLICT(region_id, machine_id) DO UPDATE SET last_mseq=excluded.last_mseq, last_hash=excluded.last_hash",
            (region, machine, mseq, cb.bid))
        for cell, its in fitems.items():
            for it in its:
                db.execute("INSERT INTO line_touch VALUES (?,?,?,?,?,?,?)",
                           (region, cell, seq, machine, it["before"], it["after"],
                            json.dumps(it["hunks"]) if it["hunks"] is not None else None))
        for cell, path in cells:
            db.execute("INSERT INTO cell_touch VALUES (?,?,?,?)", (region, cell, seq, machine))
            db.execute(
                "INSERT INTO cells(region_id, cell_id, path, kind, last_seq, last_machine, heat_7d) "
                "VALUES (?,?,?,?,?,?,1) ON CONFLICT(region_id, cell_id) DO UPDATE SET "
                "last_seq=excluded.last_seq, last_machine=excluded.last_machine, heat_7d=heat_7d+1",
                (region, cell, path, _cell_kind(cell), seq, machine))
        db.execute("UPDATE slots SET last_bundle_at=?, state='active' WHERE region_id=? AND machine_id=?",
                   (now, region, machine))
        checkpoint = None
        every = self.cfg.get("checkpoint_every", 256)
        if self.signer and every and seq % every == 0:
            checkpoint = self._checkpoint(region, reg["epoch"], seq, h)
        return {"status": "ok", "seq": seq, "h": h, "epoch": reg["epoch"], "notes": notes,
                "conflicts": conflicts, "checkpoint": checkpoint}

    def _checkpoint(self, region, epoch, seq, h) -> dict:
        body = cbor.dumps([region, epoch, seq, h])
        sig = self.signer(body)
        self._t(region).execute("INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?,?)", (region, epoch, seq, h, sig))
        return {"region": region, "epoch": epoch, "seq": seq, "h": h, "sig": sig}

    def checkpoint_now(self, region: str):
        reg = self.region(region)
        if not reg or reg["head_seq"] == 0 or not self.signer:
            return None
        last = self._t(region).execute("SELECT MAX(seq) s FROM checkpoints WHERE region_id=? AND epoch=?",
                                       (region, reg["epoch"])).fetchone()["s"]
        if last == reg["head_seq"]:
            return None
        return self._checkpoint(region, reg["epoch"], reg["head_seq"], bytes(reg["head_hash"]))

    def head(self, region: str) -> dict:
        reg = self.region(region)
        return {"epoch": reg["epoch"], "seq": reg["head_seq"], "h": bytes(reg["head_hash"])}

    def _pushes(self, rows) -> list:
        info = self._dev_info(r["machine_id"] for r in rows)
        out = []
        for r in rows:
            if r["machine_id"] in info:   # 与原来的 JOIN devices 一致：设备记录不存在的批不推送
                out.append(self.row_to_push(r, *info[r["machine_id"]]))
        return out

    def rows_since(self, region: str, since: int, limit: int) -> list:
        rows = self._t(region).execute(
            "SELECT * FROM bundles_hot WHERE region_id=? AND seq>? ORDER BY seq LIMIT ?",
            (region, since, limit)).fetchall()
        return self._pushes(rows)

    @staticmethod
    def row_to_push(r, pubkey: bytes, name: str) -> dict:
        return {
            "region": r["region_id"], "seq": r["seq"], "epoch": r["epoch"], "h": bytes(r["h"]),
            "machine": r["machine_id"], "name": name, "pk": pubkey,
            "b": bytes(r["meta"]), "sig": bytes(r["sig"]), "steps": cbor.loads(r["steps"], canonical=False),
            "notes": cbor.loads(r["notes"], canonical=False) if r["notes"] else {},
            "patch": bytes(r["patch"]) if r["patch"] is not None else None,
            "t_server": r["t_server"],
        }

    def push_row(self, region: str, seq: int) -> dict:
        r = self._t(region).execute("SELECT * FROM bundles_hot WHERE region_id=? AND seq=?", (region, seq)).fetchone()
        p = self._pushes([r])
        return p[0] if p else None

    def subscribe_snapshot(self, region: str, since_epoch: int, since_seq: int, since_h, limit: int):
        """订阅时一次性读出：头部、是否需要重置、补发的批（PBG-17-1）。"""
        hd = self.head(region)
        reset = False
        start = since_seq
        if since_seq > 0:
            if since_epoch != hd["epoch"] or since_seq > hd["seq"] or self.hash_at(region, since_seq) != since_h:
                reset = True
                start = 0
        rows = self.rows_since(region, start, limit)
        return hd, reset, start, rows

    # ------------------------------------------------------------ 租约（PBG-11）

    def _line_clash(self, db, region, cell, base_seq, machine, mine: list):
        """PBG-34：本批对这个文件的改动与 base_seq 之后别的机器的改动有没有改到同一行。
        返回 None（没撞）或 (那条 touch, [[起, 止], …] 撞到的行，1 起)。
        换算不了坐标（缺改动块、二进制、blob 链接不上）时按整个文件算撞。"""
        rows = db.execute("SELECT * FROM line_touch WHERE region_id=? AND cell_id=? ORDER BY seq",
                          (region, cell)).fetchall()
        hop = {}                                       # 改前 blob → (改后 blob, 改动块)：用来换算坐标
        for x in rows:
            if x["before"] is not None and x["after"] is not None and x["hunks"] is not None:
                hop.setdefault(bytes(x["before"]), (bytes(x["after"]), json.loads(x["hunks"])))

        def walk(src, dst):                            # src 沿改动链走到 dst 经过的改动块
            path, cur = [], src
            for _ in range(64):
                if cur == dst:
                    return path
                if cur not in hop:
                    return None
                cur, h = hop[cur]
                path.append(h)
            return None

        for x in reversed([x for x in rows if x["seq"] > base_seq and x["machine_id"] != machine]):
            for it in mine:
                if it["hunks"] is None or x["hunks"] is None or it["before"] is None or x["before"] is None:
                    return x, None
                xb, xa, mb = bytes(x["before"]), bytes(x["after"]) if x["after"] is not None else None, it["before"]
                if xa is not None and it["after"] is not None and xa == it["after"]:
                    continue                           # 两边改成一样：视为一致
                if xa is not None and walk(xa, mb) is not None:
                    continue                           # 这次改动本来就基于它
                theirs = linemap.old_ranges(json.loads(x["hunks"]))
                if xb != mb:
                    fwd, back = walk(xb, mb), walk(mb, xb)
                    if fwd is not None:
                        for h in fwd:
                            theirs = linemap.map_ranges(theirs, h, True)
                    elif back is not None:
                        for h in reversed(back):
                            theirs = linemap.map_ranges(theirs, h, False)
                    else:
                        return x, None
                hit = linemap.overlap(linemap.old_ranges(it["hunks"]), theirs)
                if hit:
                    return x, [[a + 1, max(a + 1, b)] for a, b in hit][:8]
        return None

    def _lease_conflicts(self, db, region, machine, target, path, now) -> list:
        rows = db.execute(
            "SELECT * FROM leases WHERE region_id=? AND holder_machine<>? AND expires_at>?",
            (region, machine, now)).fetchall()
        out = []
        for r in rows:
            t2 = r["target"]
            if t2 == target:
                hit = True
            elif target.startswith("g:") and t2.startswith("g:"):
                hit = globs.overlap(target[2:], t2[2:])
            elif target.startswith("g:"):
                hit = globs.match(target[2:], r["path"] or "")
            elif t2.startswith("g:"):
                hit = globs.match(t2[2:], path or "")
            else:
                hit = False
            if hit:
                out.append(r)
        return out

    @staticmethod
    def lease_view(r, now) -> dict:
        return {"id": r["id"], "target": r["target"], "path": r["path"], "mode": r["mode"],
                "holder": r["holder_machine"], "expires_in": max(0.0, round(r["expires_at"] - now, 3))}

    def lease_acquire(self, region: str, machine: str, items: list, ttl: float, now: float) -> list:
        ttl = max(1.0, min(float(ttl), 3600.0))
        db = self._t(region)
        self._begin(db)
        try:
            res = []
            own = db.execute(
                "SELECT target FROM leases WHERE region_id=? AND holder_machine=? AND expires_at>?",
                (region, machine, now)).fetchall()
            n_own = len(own)
            n_glob = sum(1 for r in own if r["target"].startswith("g:"))
            area = self.area_get(region, machine)
            for it in items:
                target, path, mode = it.get("target", ""), it.get("path", ""), it.get("mode", "exclusive")
                if mode not in ("exclusive", "shared") or not isinstance(target, str) or not target:
                    res.append({"target": target, "granted": False, "error": "bad_item"})
                    continue
                if not self._in_area(area, path):
                    res.append({"target": target, "path": path, "granted": False, "error": "out_of_area"})
                    continue
                conf = self._lease_conflicts(db, region, machine, target, path, now)
                blocking = [c for c in conf if c["mode"] == "exclusive" or mode == "exclusive"]
                hard = [c for c in conf if c["mode"] == "exclusive" and mode == "exclusive"]
                mine = db.execute(
                    "SELECT * FROM leases WHERE region_id=? AND holder_machine=? AND target=? AND expires_at>?",
                    (region, machine, target, now)).fetchone()
                entry = {"target": target, "path": path, "mode": mode,
                         "conflicts": [self.lease_view(c, now) for c in blocking]}
                if hard and target.startswith("g:"):
                    # 两边都要独占一片目录：不发给后来者，只告知（建议性，写入不拦截）
                    entry.update(granted=False)
                elif mine:
                    db.execute("UPDATE leases SET expires_at=?, mode=? WHERE id=?", (now + ttl, mode, mine["id"]))
                    entry.update(granted=True, id=mine["id"], expires_in=ttl, new=False)
                else:
                    if n_own + 1 > self.cfg["lease_max"]:
                        entry.update(granted=False, error="lease_limit")
                    elif target.startswith("g:") and n_glob + 1 > self.cfg["lease_glob_max"]:
                        entry.update(granted=False, error="glob_limit")
                    else:
                        lid = os.urandom(8).hex()
                        db.execute("INSERT INTO leases VALUES (?,?,?,?,?,?,?,?)",
                                   (lid, region, target, path, mode, machine, now, now + ttl))
                        n_own += 1
                        n_glob += target.startswith("g:")
                        entry.update(granted=True, id=lid, expires_in=ttl, new=True)
                res.append(entry)
            self._commit(db)
            return res
        except Exception:
            self._rollback(db)
            raise

    def lease_renew(self, region: str, machine: str, ids: list, ttl: float, now: float) -> list:
        ttl = max(1.0, min(float(ttl), 3600.0))
        db = self._t(region)
        ok = []
        for lid in ids:
            cur = db.execute(
                "UPDATE leases SET expires_at=? WHERE id=? AND region_id=? AND holder_machine=? AND expires_at>?",
                (now + ttl, lid, region, machine, now))
            if cur.rowcount:
                ok.append(lid)
        return ok

    def lease_release(self, region: str, machine: str, ids: list) -> list:
        db = self._t(region)
        out = []
        for lid in ids:
            r = db.execute("SELECT * FROM leases WHERE id=? AND region_id=? AND holder_machine=?",
                           (lid, region, machine)).fetchone()
            if r:
                db.execute("DELETE FROM leases WHERE id=?", (lid,))
                out.append(r)
        return out

    def lease_force(self, region: str, machine: str, lid: str, now: float, holder_offline_for) -> tuple:
        """PBG-11-4：持有人本人，或持有机器离线超过 TTL 后任何成员可强制释放；每次记审计。"""
        db = self._t(region)
        r = db.execute("SELECT * FROM leases WHERE id=? AND region_id=?", (lid, region)).fetchone()
        if not r:
            return False, "not_found", None
        holder = r["holder_machine"]
        ttl = self.cfg["lease_ttl"]
        if holder != machine and (holder_offline_for is None or holder_offline_for < ttl):
            return False, "holder_online", None
        db.execute("DELETE FROM leases WHERE id=?", (lid,))
        self.audit("lease.force", region, machine, f"{lid} held by {holder}")
        return True, "ok", r

    def lease_expire(self, now: float) -> list:
        out = []
        for t in self._all_teams():
            rows = t.execute("SELECT * FROM leases WHERE expires_at<=?", (now,)).fetchall()
            if rows:
                t.execute("DELETE FROM leases WHERE expires_at<=?", (now,))
                out += rows
        return out

    def leases_list(self, region: str, now: float) -> list:
        return [self.lease_view(r, now) for r in self._t(region).execute(
            "SELECT * FROM leases WHERE region_id=? AND expires_at>? ORDER BY acquired_at", (region, now))]

    def restart_grace(self, now: float) -> None:
        """PBG-30-1：服务器重启时租约到期时间统一顺延到「启动时间 + 60 秒」。"""
        g = self.cfg["restart_lease_grace"]
        for t in self._all_teams():
            t.execute("UPDATE leases SET expires_at=MAX(expires_at, ?)", (now + g,))

    # ------------------------------------------------------------ 空位（PBG-12）

    def slot_acquire(self, region: str, machine: str, limit, now: float) -> dict:
        db = self._t(region)
        if db.execute("SELECT 1 FROM slots WHERE region_id=? AND machine_id=?", (region, machine)).fetchone():
            return {"ok": True}
        n = db.execute("SELECT COUNT(*) c FROM slots WHERE region_id=?", (region,)).fetchone()["c"]
        if limit is None or n < limit:
            db.execute("INSERT INTO slots VALUES (?,?,?,?,?)", (region, machine, "active", now, now))
            return {"ok": True}
        return {"ok": False, "holders": self.slot_holders(region, now)}

    def slot_holders(self, region: str, now: float) -> list:
        idle = self.cfg["slot_idle"]
        rows = self._t(region).execute("SELECT * FROM slots WHERE region_id=?", (region,)).fetchall()
        info = self._dev_info(r["machine_id"] for r in rows)
        return [{"machine": r["machine_id"], "name": info[r["machine_id"]][1], "last_bundle_at": r["last_bundle_at"],
                 "idle": (now - (r["last_bundle_at"] or 0)) > idle}
                for r in rows if r["machine_id"] in info]

    def slot_release(self, region: str, machine: str) -> list:
        db = self._t(region)
        db.execute("DELETE FROM slots WHERE region_id=? AND machine_id=?", (region, machine))
        rows = db.execute("SELECT * FROM leases WHERE region_id=? AND holder_machine=?", (region, machine)).fetchall()
        db.execute("DELETE FROM leases WHERE region_id=? AND holder_machine=?", (region, machine))
        return rows

    def slot_replace(self, region: str, requester: str, target: str, now: float) -> tuple:
        """第一版只支持顶替「空闲」空位（PBG-12-3）；向在用空位发起询问的 60 秒流程见 PBV-9 简化点。"""
        db = self._t(region)
        r = db.execute("SELECT * FROM slots WHERE region_id=? AND machine_id=?", (region, target)).fetchone()
        if not r:
            return False, "not_holder", []
        if now - (r["last_bundle_at"] or 0) <= self.cfg["slot_idle"]:
            return False, "not_idle", []
        released = self.slot_release(region, target)
        db.execute("INSERT INTO slots VALUES (?,?,?,?,?)", (region, requester, "active", now, now))
        self.audit("slot.replace", region, requester, f"replaced idle {target}")
        return True, "ok", released

    # ------------------------------------------------------------ 工作区（PB-50）

    @staticmethod
    def _area_view(r) -> dict:
        return {"machine": r["machine_id"], "globs": json.loads(r["globs"]), "last_change": r["last_change"]}

    def area_get(self, region: str, machine: str):
        r = self._t(region).execute("SELECT * FROM areas WHERE region_id=? AND machine_id=?",
                                    (region, machine)).fetchone()
        return self._area_view(r) if r else None

    def area_overlap(self, region: str, machine: str, globs_: list, online: set, limit: int):
        """PB-102-5：加上这台后，有没有哪一处被超过 limit 个工作区覆盖。只数在线设备；整个仓库不计。"""
        if globs_ == ["**"]:
            return None
        others = {a["machine"]: a["globs"] for a in self.areas_list(region)
                  if a["machine"] != machine and a["machine"] in online and a["globs"] != ["**"]}
        if len(others) < limit:
            return None
        marks = [r["path"] for r in self._t(region).execute(
            "SELECT path FROM cells WHERE region_id=? AND kind='file'", (region,))]
        for gs in [globs_, *others.values()]:
            for g in gs:
                if not any(c in g for c in "*?"):
                    marks.append(g)
                elif g.endswith("/**") and not any(c in g[:-3] for c in "*?"):
                    marks.append(g[:-2] + "\x01")     # 目录范围的样本：还没有文件也能判
        for p in marks:
            if any(globs.match(g, p) for g in globs_):
                hit = [m for m, gs in others.items() if any(globs.match(g, p) for g in gs)]
                if len(hit) >= limit:
                    return {"path": p.replace("\x01", "**"), "machines": sorted(hit)}
        return None

    def area_set(self, region: str, machine: str, globs_: list, now: float, cooldown: float, online=()) -> dict:
        """PB-50：每台机器在一个区域里只有一个当前工作区。每次声明变化都受冷却限制，
        第一次声明和重报相同的值除外。服务器的判定为准。"""
        cur = self.area_get(region, machine)
        last = cur["last_change"] if cur else 0.0
        if cur is None or globs_ != cur["globs"]:
            wait = cooldown - (now - last) if last else 0
            if wait > 0:
                return {"ok": False, "error": "cooldown", "wait": round(wait, 1), "area": cur}
            limit = self.cfg.get("area_overlap_max", 4)
            full = self.area_overlap(region, machine, globs_, set(online), limit)
            if full:
                return {"ok": False, "error": "area_full", "limit": limit, **full, "area": cur}
            last = now
        self._t(region).execute(
            "INSERT INTO areas VALUES (?,?,?,?,?) ON CONFLICT(region_id, machine_id) DO UPDATE SET "
            "globs=excluded.globs, last_change=excluded.last_change, t=excluded.t",
            (region, machine, json.dumps(globs_, ensure_ascii=False), last, now))
        self.audit("area.set", region, machine, json.dumps(globs_, ensure_ascii=False)[:200])
        return {"ok": True, "area": {"machine": machine, "globs": globs_, "last_change": last}}

    def _in_area(self, area, path: str) -> bool:
        """PB-50-2：服务器也按工作区拦租约，防止旧客户端或改过的客户端绕过。没登记过工作区等于整个区域。"""
        if area is None or not path:
            return True
        return any(globs.match(g, path) for g in list(area["globs"]) + list(self.cfg.get("area_always", [])))

    def areas_list(self, region: str) -> list:
        return [self._area_view(r) for r in self._t(region).execute(
            "SELECT * FROM areas WHERE region_id=? ORDER BY machine_id", (region,))]

    # ------------------------------------------------------------ 冲突单、git 挂接

    @staticmethod
    def task_state(stage, members) -> str:        # PBS-48-1
        return stage or ("doing" if members else "open")

    def collab(self, region, machine, req, acct=None):
        """PB-59..61: serialized in the existing team DB worker."""
        db = self._t(region)
        action = req.get("action")
        def field(key, limit=100):
            v = req.get(key, "")
            return privacy.scrub_text(v, limit).strip() if isinstance(v, str) else ""
        if req["t"] == "conflict.report":
            path=privacy.safe_rel_path(req.get("path"))
            seq=req.get("seq")
            if not path or not isinstance(seq,int) or not 0<seq<2**63:
                return {"ok":False,"error":"invalid_report"}
            from pbcore.objects import file_cell,sha256
            cell=file_cell(path)
            peer=db.execute("SELECT machine_id FROM cell_touch WHERE region_id=? AND cell_id=? AND seq=?",
                            (region,cell,seq)).fetchone()
            if not peer or peer[0]==machine:
                return {"ok":False,"error":"invalid_peer"}
            existing=db.execute("""SELECT id FROM conflicts WHERE region_id=? AND cell_id=? AND state='open'
                AND ((seq_early=? AND assignee=?) OR (seq_late=? AND machine_early=?))""",
                (region,cell,seq,machine,seq,machine)).fetchone()
            if existing:
                return {"ok":True,"idempotent":True}
            cid=sha256(conflict_id(region,cell,seq,seq)+machine.encode())[:16]
            created=db.execute("INSERT OR IGNORE INTO conflicts VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                (cid,region,cell,seq,seq,peer[0],machine,"open",None,time.time()))
            if not created.rowcount:
                return {"ok":True,"idempotent":True}
            return {"ok":True,"conflict":dict(id=cid.hex(),cell=cell,path=path,seq_early=seq,
                seq_late=seq,machine_early=peer[0],assignee=machine,state="open")}
        if req["t"] == "probe.report":                          # PBS-35：运行时探测，按 10 分钟半衰期累计活跃度
            pairs = req.get("pairs")
            if not isinstance(pairs, list) or len(pairs) > 2000:
                return {"ok": False, "error": "invalid_report"}
            now, kept = time.time(), 0
            for row in pairs:
                if not isinstance(row, list) or len(row) != 4:
                    continue
                a, b, n, t = privacy.safe_rel_path(row[0]), privacy.safe_rel_path(row[1]), row[2], row[3]
                if not a or not b or a == b or len(a) > 400 or len(b) > 400 or type(n) is not int or not 0 < n <= 10**9:
                    continue
                t = min(now, float(t)) if type(t) in (int, float) else now
                old = db.execute("SELECT n, recent, last_t FROM probe_edges WHERE region=? AND a=? AND b=?", (region, a, b)).fetchone()
                if old:
                    rec = old[1] * 0.5 ** (max(0.0, now - old[2]) / 600) + n
                    db.execute("UPDATE probe_edges SET n=?, recent=?, last_t=? WHERE region=? AND a=? AND b=?",
                               (min(old[0] + n, 2**62), rec, max(old[2], t), region, a, b))
                else:
                    db.execute("INSERT INTO probe_edges VALUES (?,?,?,?,?,?)", (region, a, b, n, float(n), t))
                kept += 1
            Store._probe_cache.pop(region, None)
            return {"ok": True, "pairs": kept}
        if req["t"] == "smoke.list":
            module = field("module")
            record = db.execute("SELECT latest, previous FROM smoke_cache WHERE region=? AND module=?",
                                (region,module)).fetchone()
            return {"ok":True,"module":module,"runs":[json.loads(x) for x in record or () if x]}
        if req["t"] == "smoke.report":
            script = privacy.safe_rel_path(req.get("script"))
            if not script or len(script) > 260 or script != field("script",260):
                return {"ok":False,"error":"invalid_script"}
            if req.get("module") and field("module") != req["module"]:
                return {"ok":False,"error":"invalid_module"}
            module = field("module") or ((script or "").rpartition("/")[0] or ".")
            ms = req.get("ms", 0)
            if not script or req.get("result") not in ("pass","fail","run") or type(ms) is not int or not 0 <= ms < 2**63:
                return {"ok":False, "error":"invalid_report"}
            row = dict(script=script, result=req["result"], cmd=field("cmd",300), ms=ms, machine=machine, time=time.time())
            prev = db.execute("SELECT latest FROM smoke_cache WHERE region=? AND module=?", (region,module)).fetchone()
            db.execute("INSERT OR REPLACE INTO smoke_cache VALUES (?,?,?,?)",
                       (region,module,json.dumps(row),prev[0] if prev else None))
            return {"ok":True,"module":module,"runs":[row]+([json.loads(prev[0])] if prev else [])}
        if req["t"] == "task.update" and action == "list":     # PB-65：看全部任务
            rows = db.execute("SELECT task, title, members, descr, range, poster, state, note, img, poster_acct, batch FROM board_tasks WHERE region=? "
                              "ORDER BY rowid DESC LIMIT 200", (region,)).fetchall()
            names = {}
            return {"ok": True, "tasks": [dict(task=x[0], title=x[1], **self.task_names(x[5], json.loads(x[2]), names, x[9]), desc=x[3] or "",
                                               range=json.loads(x[4] or "[]"), poster=x[5],
                                               state=self.task_state(x[6], json.loads(x[2])), note=x[7] or "",
                                               files=image.info(self, region, json.loads(x[8] or "[]")), batch=x[10] or "") for x in rows]}
        if req["t"] == "task.update":
            task = field("task")
            rng = req.get("range")
            if rng is not None:
                if not (isinstance(rng, list) and len(rng) <= 32 and all(isinstance(x, str) and 0 < len(x) <= 200 for x in rng)):
                    return {"ok": False, "error": "invalid_range"}
                rng = [privacy.scrub_text(x, 200).strip() for x in rng]
            if not task or task != req["task"] or "\n" in task:
                return {"ok":False,"error":"invalid_task"}
            key = (region,task)
            r = db.execute("SELECT title, members, state, poster, note, img, poster_acct, batch FROM board_tasks WHERE region=? AND task=?",key).fetchone()
            if r and r[6]:                                    # PBS-57-2：网页发布的，本账号的任何设备都算发布者
                me_ = self.db.execute("SELECT account_id FROM devices WHERE machine_id=?", (machine,)).fetchone()
                is_poster = bool(me_) and me_[0] == r[6]
            else:
                is_poster = bool(r) and machine == r[3]
            if action == "publish" and not r and field("title"):
                img = image.check(self, region, req.get("img") or [], task=True)            # PBS-56-3
                if img is None:
                    return {"ok": False, "error": "bad_file"}
                db.execute("INSERT INTO board_tasks (region, task, title, members, descr, range, poster, img, poster_acct, batch) VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (*key, field("title"), "[]", field("desc", 500), json.dumps(rng or []), machine, json.dumps(img) if img else None, acct, field("batch", 40) or None))
                return {"ok":True,"task":task,"state":"open", **({"files": len(img)} if img else {})}
            if not r:
                return {"ok":False,"error":"unknown_task"}
            stage, note = r[2], r[4] or ""
            if stage == "verified" and action in ("claim", "release", "confirm", "range"):      # PBS-48-3
                return {"ok": False, "error": "task_verified", "state": stage}
            if action in ("done", "verified", "reopen"):       # PBS-48-2：逐级往前，没通过就退回
                team = json.loads(r[1])
                state = self.task_state(stage, team)
                inside = machine in {x["machine"] for x in team}
                if not inside and (action == "done" or not is_poster):
                    return {"ok": False, "error": "not_participant", "state": state}
                if state not in {"done": ("doing",), "verified": ("verifying",), "reopen": ("verifying", "verified")}[action]:
                    return {"ok": False, "error": "invalid_state", "state": state}
                note = field("note", 300)
                if action == "verified" and not note:
                    return {"ok": False, "error": "note_required", "state": state}
                stage = {"done": "verifying", "verified": "verified", "reopen": None}[action]
                db.execute("UPDATE board_tasks SET state=?, note=?, state_by=?, state_at=? WHERE region=? AND task=?",
                           (stage, note, machine, time.time(), *key))
                return {"ok": True, "task": task, "title": r[0], "members": team, "state": self.task_state(stage, team), "note": note}
            if action == "range":                              # PB-64、PB-65：只有发布者和任务成员能改范围
                if rng is None:
                    return {"ok": False, "error": "invalid_range"}
                pr = db.execute("SELECT members FROM board_tasks WHERE region=? AND task=?", key).fetchone()
                if not is_poster and machine not in {x["machine"] for x in json.loads(pr[0])}:
                    return {"ok": False, "error": "not_participant"}
                db.execute("UPDATE board_tasks SET range=? WHERE region=? AND task=?", (json.dumps(rng), *key))
                return {"ok": True, "task": task, "range": rng}
            if action == "batch":                              # PBS-59
                if not is_poster and machine not in {x["machine"] for x in json.loads(r[1])}:
                    return {"ok": False, "error": "not_participant"}
                db.execute("UPDATE board_tasks SET batch=? WHERE region=? AND task=?", (field("batch", 40) or None, *key))
                return {"ok": True, "task": task, "batch": field("batch", 40)}
            members = json.loads(r[1])
            me = next((x for x in members if x["machine"] == machine),None)
            msg = ""
            if action == "claim":
                if not me:
                    msg = "加入了" if members else "领取了"
                    me = {"machine":machine,"confirmed":False}
                    members.append(me)
                elif not me["confirmed"]:
                    msg = "领取了" if members[0]==me else "加入了"
            elif action == "release" and me:
                members.remove(me)
            elif action == "confirm" and me:
                me["confirmed"]=True
            elif action != "get":
                return {"ok":False,"error":"invalid_action"}
            if action != "get":
                db.execute("UPDATE board_tasks SET members=? WHERE region=? AND task=?",(json.dumps(members),*key))
            files = image.info(self, region, json.loads(r[5] or "[]"))
            if msg and files:
                msg_files = f"。任务带 {len(files)} 个附件，用 task_update action=files 取回再看"
            else:
                msg_files = ""
            return dict(ok=True,task=task,title=r[0],members=members,files=files,batch=r[7] or "",state=self.task_state(stage,members),note=note,owner=members[0]["machine"] if members else None,
                        agent_message=f"本机{msg} {task}（{r[0]}）任务，请及时和操作员确认{msg_files}" if msg else "")
        try:
            cid = bytes.fromhex(req.get("cid",""))
        except (ValueError,TypeError):
            return {"ok":False,"error":"invalid_id"}
        r=db.execute("SELECT * FROM conflicts WHERE region_id=? AND id=? AND state='open'",(region,cid)).fetchone()
        if not r or machine not in (r["machine_early"],r["assignee"]):
            return {"ok":False,"error":"not_participant"}
        prior=json.loads(r["discussion"] or "{}")
        if action not in ("propose","yield","accept","merged"):
            return {"ok":False,"error":"invalid_action"}
        other = prior.get("from") not in (None,machine)
        if action == "accept" and not (other and prior["action"]=="yield"):
            return {"ok":False,"error":"need_peer_yield"}
        closed = action=="accept" or (action=="merged" and other and prior["action"]=="merged")
        discussion={"action":action,"from":machine,"note":field("note",300)}
        state="closed" if closed else "open"
        db.execute("UPDATE conflicts SET discussion=?,state=? WHERE region_id=? AND id=?",
                   (json.dumps(discussion),state,region,cid))
        return {"ok":True,"conflict":{"id":cid.hex(),"machine_early":r["machine_early"],"assignee":r["assignee"],
                                       "discussion":discussion,"state":state}}

    def conflicts_list(self, region: str, state=None) -> list:
        q = "SELECT * FROM conflicts WHERE region_id=?"
        args = [region]
        if state:
            q += " AND state=?"
            args.append(state)
        return [{"id": bytes(r["id"]), "cell": r["cell_id"], "seq_early": r["seq_early"], "seq_late": r["seq_late"],
                 "machine_early": r["machine_early"], "assignee": r["assignee"], "state": r["state"], "discussion": json.loads(r["discussion"] or "{}")}
                for r in self._t(region).execute(q + " ORDER BY seq_late", args)]

    def conflict_close(self, region: str, cid: bytes, machine: str) -> bool:
        cur = self._t(region).execute(
            "UPDATE conflicts SET state='closed' WHERE id=? AND region_id=? AND (assignee=? OR machine_early=?)",
            (cid, region, machine, machine))
        return cur.rowcount > 0

    # ------------------------------------------------------------ 备份、自检、注销、导出（PBG-33-12、13、14）

    def backup(self, out_dir: str, keep: int = 14, now: float | None = None) -> list:
        """VACUUM INTO：目录库和每个团队库各一份快照，放到 out_dir/<日期>/；只留最近 keep 份。
        加密和异地（D 盘、HF 私有桶）由部署脚本负责，这里只出明文快照。"""
        day = time.strftime("%Y%m%d-%H%M%S", time.localtime(now or time.time()))
        d = os.path.join(out_dir, day)
        os.makedirs(d, exist_ok=True)
        made = []
        self.db.execute("VACUUM INTO ?", (os.path.join(d, "directory.db"),))
        made.append("directory.db")
        for org in [r["org_id"] for r in self.db.execute("SELECT org_id FROM teams").fetchall()]:
            t = self._team_by_org(org)
            sb = self.sandbox(org)   # PBS-39-3：团队库备份写进各自的沙箱，按板各留 keep 份
            if sb:
                made.append(sb.backup(t, day, keep))
        # ----2026-12-20 01:15 非日期目录（before-<提交>）按名字排在最后，永远占着一个保留名额 PBS-38s
        olds = sorted(x for x in os.listdir(out_dir) if os.path.isdir(os.path.join(out_dir, x))
                      and re.fullmatch(r"\d{8}-\d{6}", x))
        # ----2026-12-20 01:15 非日期目录（before-<提交>）按名字排在最后，永远占着一个保留名额 PBS-38e
        for x in olds[:-keep] if keep > 0 else []:
            p = os.path.join(out_dir, x)
            for fn in os.listdir(p):
                os.unlink(os.path.join(p, fn))
            os.rmdir(p)
        return made

    def fsck(self) -> list:
        """PRAGMA integrity_check 加日志哈希链从头重算（同 git fsck）。返回问题列表，空表示正常。"""
        bad = []
        if self.db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            bad.append("directory: integrity_check failed")
        for org in [r["org_id"] for r in self.db.execute("SELECT org_id FROM teams").fetchall()]:
            t = self._team_by_org(org)
            if t.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                bad.append(f"team {self.team_dir(org)}: integrity_check failed")
                continue
            for reg in t.execute("SELECT * FROM regions").fetchall():
                h, n = ZERO32, 0
                for r in t.execute("SELECT seq, bundle_id, h FROM bundles_hot WHERE region_id=? ORDER BY seq", (reg["id"],)):
                    if r["seq"] != n + 1:
                        break                          # 冷存的段不在热表里：从热表第一条接着验
                    h = log_hash(h, r["seq"], bytes(r["bundle_id"]))
                    if h != bytes(r["h"]):
                        bad.append(f"region {reg['id']}: hash chain broken at seq {r['seq']}")
                        break
                    n = r["seq"]
                else:
                    if n == reg["head_seq"] and n and bytes(reg["head_hash"]) != h:
                        bad.append(f"region {reg['id']}: head hash mismatch")
        return bad

    def account_delete(self, account: str) -> int:
        """PBG-33-14：注销账号。批原样保留（PBG-32-12），设备名改成「已注销成员」并吊销，成员关系删除。"""
        rows = self.db.execute("SELECT machine_id FROM devices WHERE account_id=?", (account,)).fetchall()
        now = time.time()
        self.db.execute("UPDATE devices SET name='已注销成员', account_id='deleted:' || machine_id, "
                        "revoked_at=COALESCE(revoked_at, ?) WHERE account_id=?", (now, account))
        chat.forget(self, account)
        thesis.forget(self, account)                  # KT-4
        comfy.forget(self, account)                   # CU-5-5
        compute.forget(self, account)
        self.db.execute("DELETE FROM org_members WHERE account_id=?", (account,))
        self.audit("account_delete", detail=f"{len(rows)} devices")
        return len(rows)

    def team_export(self, org: str) -> dict:
        """PBG-33-14：团队管理员导出本团队数据：区域、批原文（十六进制）、冲突、工作区。"""
        t = self._team_by_org(org)
        if t is None:
            return {}
        out = {"org": org, "regions": []}
        for reg in t.execute("SELECT * FROM regions").fetchall():
            rid = reg["id"]
            out["regions"].append({
                "id": rid, "tier": reg["tier"], "epoch": reg["epoch"], "head_seq": reg["head_seq"],
                "bundles": [{"seq": r["seq"], "machine": r["machine_id"], "mseq": r["mseq"], "t": r["t_server"],
                             "meta": bytes(r["meta"]).hex(), "steps": bytes(r["steps"]).hex(), "sig": bytes(r["sig"]).hex()}
                            for r in t.execute("SELECT * FROM bundles_hot WHERE region_id=? ORDER BY seq", (rid,))],
                "conflicts": [{**c, "id": c["id"].hex()} for c in self.conflicts_list(rid)],
                "areas": self.areas_list(rid)})
        return out

    # ---------------------------------------------------------------- 文件索引（PBS-32）
    def _index_patch(self, db, region: str, patch, seq: int) -> None:
        st = db.execute("SELECT seq FROM index_state WHERE region_id=?", (region,)).fetchone()
        if st is None and seq > 1:
            return                          # 还没补建过：留给 _index_backfill，按序号从头建
        if patch:
            try:
                files = content.decode(bytes(patch))
            except Exception:
                files = {}
            for path, pair in files.items():
                new = pair[1] if isinstance(pair, (list, tuple)) and len(pair) > 1 else None
                if new is None:
                    db.execute("DELETE FROM file_index WHERE region_id=? AND path=?", (region, path))
                    continue
                ix = refidx.index_file(path, bytes(new))
                if ix is None:
                    continue
                db.execute("INSERT OR REPLACE INTO file_index VALUES (?,?,?,?,?)", (region, path, json.dumps(ix["heads"], ensure_ascii=False),
                           json.dumps(ix["refs"], ensure_ascii=False), json.dumps(ix["xref"])))
        db.execute("INSERT OR REPLACE INTO index_state VALUES (?,?)", (region, seq))

    def _index_backfill(self, t, region: str) -> None:
        st = t.execute("SELECT seq FROM index_state WHERE region_id=?", (region,)).fetchone()
        head = (t.execute("SELECT head_seq FROM regions WHERE id=?", (region,)).fetchone() or [0])[0]
        if st is not None or not head:
            return
        t.execute("INSERT OR REPLACE INTO index_state VALUES (?,?)", (region, 0))
        for r in t.execute("SELECT seq, patch FROM bundles_hot WHERE region_id=? ORDER BY seq", (region,)).fetchall():
            self._index_patch(t, region, r["patch"], r["seq"])
        t.commit()

    _ref_cache: dict = {}
    _probe_cache: dict = {}

    def _probe_view(self, t, region: str, paths: list, now: float) -> list:
        """PBS-35：快照里的运行时连线，下标指 paths；recent 衰减到现在。"""
        ix = {p: i for i, p in enumerate(paths)}
        out = []
        for a, b, n, rec, last in t.execute("SELECT a, b, n, recent, last_t FROM probe_edges WHERE region=? ORDER BY recent DESC LIMIT 20000", (region,)):
            if a in ix and b in ix:
                out.append([ix[a], ix[b], n, round(rec * 0.5 ** (max(0.0, now - last) / 600), 3), round(last, 1)])
        out.sort(key=lambda r: -r[3])
        return out[:5000]
    _doc_cache: dict = {}

    def doc_text(self, region: str, path: str) -> str | None:
        """PBS-34：区域里这份 .md 最新的内容；没有、已删除、太大返回 None。"""
        if not isinstance(path, str) or not path.lower().endswith((".md", ".markdown")) or len(path) > 400:
            return None
        t = self._t(region)
        if t is None:
            return None
        head = (t.execute("SELECT head_seq FROM regions WHERE id=?", (region,)).fetchone() or [0])[0]
        key = (region, head, path)
        if key in Store._doc_cache:
            return Store._doc_cache[key]
        out = None
        for r in t.execute("SELECT patch FROM bundles_hot WHERE region_id=? ORDER BY seq DESC", (region,)):
            if not r["patch"]:
                continue
            try:
                files = content.decode(bytes(r["patch"]))
            except Exception:
                continue
            if path in files:
                pair = files[path]
                new = pair[1] if isinstance(pair, (list, tuple)) and len(pair) > 1 else None
                if new is not None and len(new) <= refidx.MAX_BYTES:
                    out = bytes(new).decode("utf-8", "replace")
                break
        if len(Store._doc_cache) > 64:
            Store._doc_cache.clear()
        Store._doc_cache[key] = out
        return out

    def _index_view(self, t, region: str, paths: list, head: int) -> dict:
        key = (region, head, len(paths))
        hit = Store._ref_cache.get(region)
        if hit and hit[0] == key:
            return hit[1]
        self._index_backfill(t, region)
        heads, xref, raw = {}, {}, {}
        for r in t.execute("SELECT path, heads, refs, xref FROM file_index WHERE region_id=?", (region,)):
            if r["heads"] and r["heads"] != "[]":
                heads[r["path"]] = json.loads(r["heads"])
            if r["xref"] and r["xref"] != "[]":
                xref[r["path"]] = json.loads(r["xref"])
            if r["refs"] and r["refs"] != "[]":
                raw[r["path"]] = json.loads(r["refs"])
        view = {"refs": refidx.resolve_all(paths, raw), "heads": heads, "xref": xref}
        Store._ref_cache[region] = (key, view)
        return view

    @staticmethod
    def _git_known(t, region: str, cid: str, repo: str) -> bool:
        """这个提交已经有了；之前收起过的恢复显示（PBS-58-2）。"""
        r = t.execute("SELECT MAX(IFNULL(gone,0)) FROM git_links WHERE region_id=? AND commit_id=? AND IFNULL(repo,'')=?", (region, cid, repo)).fetchone()[0]
        if r:
            t.execute("UPDATE git_links SET gone=NULL WHERE region_id=? AND commit_id=? AND IFNULL(repo,'')=?", (region, cid, repo))
        return r is not None

    def git_history(self, region: str, machine: str, m: dict) -> int:
        """PBS-33：往期提交按（区域、仓库、提交号）去重写入。"""
        t = self._t(region)
        repo = str(m.get("repo") or "")[:40]
        n = 0
        # ----2026-12-20 22:05 提交记录每个区域没有上限，成员可以无限写满磁盘：每区域最多 GIT_MAX 条 BH-84s
        room = GIT_MAX - t.execute("SELECT COUNT(*) FROM git_links WHERE region_id=?", (region,)).fetchone()[0]
        commits = m.get("commits") if isinstance(m.get("commits"), list) else []
        # ----2026-12-20 22:05 提交记录每个区域没有上限，成员可以无限写满磁盘：每区域最多 GIT_MAX 条 BH-84e
        gone = m.get("gone") if isinstance(m.get("gone"), list) else []
        for x in gone[:200]:                              # PBS-58：只能收起本设备上报的
            t.execute("UPDATE git_links SET gone=1 WHERE region_id=? AND commit_id=? AND IFNULL(repo,'')=? AND machine_id=?",
                      (region, str(x)[:64], repo, machine))
        for c in commits[:100]:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("commit", ""))[:64]
            if not cid or self._git_known(t, region, cid, repo):
                continue
            if n >= room:
                break
            parents = [str(x)[:64] for x in (c.get("parents") or [])[:4]]
            t.execute('INSERT INTO git_links(region_id, machine_id, commit_id, author_name, t, mseq_from, mseq_to, files, "add", del, repo, parents, subject) '
                      "VALUES (?,?,?,?,?,0,0,?,?,?,?,?,?)",
                      (region, machine, cid, privacy.scrub_text(str(c.get("author", "")), 100), int(c.get("time", 0) or 0),
                       int(c.get("files", 0) or 0), int(c.get("add", 0) or 0), int(c.get("del", 0) or 0), repo,
                       json.dumps(parents), privacy.scrub_text(str(c.get("subject", "")), 120)))
            n += 1
        t.commit()
        return n

    def git_link(self, region: str, machine: str, link: dict) -> None:
        # ----2026-12-18 11:18 提交时间从 time 字段读取（t 是消息类型键） PBV-14s
        t = self._t(region)
        repo, cid = str(link.get("repo") or "")[:40], str(link.get("commit", ""))[:64]
        if self._git_known(t, region, cid, repo):
            t.commit()
            return                                  # PBS-33：历史里已经有了
        # ----2026-12-20 22:05 提交记录每个区域没有上限，成员可以无限写满磁盘：每区域最多 GIT_MAX 条 BH-84s
        if t.execute("SELECT COUNT(*) FROM git_links WHERE region_id=?", (region,)).fetchone()[0] >= GIT_MAX:
            return
        # ----2026-12-20 22:05 提交记录每个区域没有上限，成员可以无限写满磁盘：每区域最多 GIT_MAX 条 BH-84e
        t.execute('INSERT INTO git_links(region_id, machine_id, commit_id, author_name, t, mseq_from, mseq_to, files, "add", del, repo, parents, subject) '
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            region, machine, cid, str(link.get("author", ""))[:100],
            int(link.get("time", 0)), int(link.get("mseq_from", 0)), int(link.get("mseq_to", 0)),
            int(link.get("files", 0)), int(link.get("add", 0)), int(link.get("del", 0)), repo,
            json.dumps([str(x)[:64] for x in (link.get("parents") or [])[:4]]), privacy.scrub_text(str(link.get("subject", "")), 120)))
        # ----2026-12-18 11:18 提交时间从 time 字段读取（t 是消息类型键） PBV-14e
