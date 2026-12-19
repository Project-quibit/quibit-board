# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""本机守护进程（PBD-1 至 PBD-10，对应 PBG-8、PBG-9、PBG-13-2、PBG-17、PBG-27）。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

from pbcore import cbor, globs, objects as O, privacy, proto
from pbcore.ratelimit import TokenBucket

from . import codeowners, features, pushhint, secretscan, stepcap, update
from .chain import Chain, Entry
from .chainlock import ChainLock
from .gitlayer import Git
from .localstore import RecordFile, load_config, load_or_create_key, read_json, write_json
from .netclient import Conn

log = logging.getLogger("pb.daemon")

BUNDLE_BUDGET = O.BUNDLE_META_MAX - 1024  # 给批元数据本身留出余量
MAX_INFLIGHT = 64


class Daemon:
    def __init__(self, repo: str):
        self.git = Git(repo)
        self.rgit = Git(repo)  # 只读线程用的另一组常驻进程（PBD-1）
        self.pb_dir = self.git.pb_dir
        os.makedirs(self.pb_dir, exist_ok=True)
        self.cfg = load_config(self.pb_dir)
        if not self.cfg["region"] or not self.cfg["server"]:
            raise SystemExit("not initialised: run `pb init` first")
        self.region = self.cfg["region"]
        self.priv = load_or_create_key(self.pb_dir if self.cfg.get('paired') else None)
        self.pub = O.pub_bytes(self.priv)
        self.machine = O.machine_id_from_pub(self.pub)
        self.chain_lock = ChainLock(self.git.common_dir, self.region, self.machine, self.git.top)   # PBA-8-10
        self.chain = Chain(self.git, self.region, self.machine, self.priv)
        self.gx = ThreadPoolExecutor(1, thread_name_prefix="pb-git")
        self.rx = ThreadPoolExecutor(1, thread_name_prefix="pb-read")

        self.state_path = os.path.join(self.pb_dir, "state.json")
        self.state = read_json(self.state_path, {}) or {}
        self.state.setdefault("applied_seq", 0)
        self.state.setdefault("applied_h", O.ZERO32.hex())
        self.state.setdefault("epoch", 0)
        self.state.setdefault("peers", {})
        self.state.setdefault("pending_links", [])
        self.seed_paths = set()
        self.state.setdefault("last_link_mseq", 0)
        if self.git.children:
            self.state.setdefault("repo_heads",{n:c.head() for n,c in self.git.children.items()})
            self.state.setdefault("area",{"globs":["code/**","docs/**"],"last_change":0.0,"synced":True})
        if "globs" not in self.state.get("area", {}):
            self.state["area"] = {"globs": ["**"], "last_change": 0.0, "synced": True}
            # PBG-33-17：仓库里有 CODEOWNERS 时，按它给本人生成默认工作区（只作初值，不算一次声明）
            who = set(self.cfg.get("owner_ids") or [])
            rc, em = self.git.run_rc("config", "user.email")
            if rc == 0 and em.strip():
                who.add(em.decode().strip())
            g = codeowners.default_area(self.git.top, who)
            if g:
                self.state["area"] = {"globs": g, "last_change": 0.0, "synced": False, "from": "CODEOWNERS"}
        self.areas = {}   # 区域里其他机器的工作区（PB-50）
        self.feat = features.Watch(self.pb_dir)   # PB-91：高级功能逐项开关
        self._push = (0.0, None)                  # PBD-33：待推送检查缓存（时间, 结果）
        self._push_hinted = ("", 0.0)             # 上次在 step_commit 里提醒的内容和时间
        self._feat_t = 0.0
        self._feat_on = tuple(features.summary(self.feat.get())["on"])
        self._feat_migr = bool(features.summary(self.feat.get()).get("migrated"))
        self.local_ignore_rules()
        if "last_head" not in self.state:
            self.state["last_head"] = self.git.head()

        self.pending_file = RecordFile(os.path.join(self.pb_dir, "pending.cborl"))
        tip_steps = set()
        if self.chain.tip:
            tip_steps = {O.step_id(s) for s in Entry.from_commit(self.git, self.chain.tip).steps}
        self.pending = [r for r in self.pending_file.read_all() if O.step_id(bytes(r["sb"])) not in tip_steps]
        for r in self.pending:  # 待发步的内容还没进影子 tree：让快照先认得它们
            for mode, oid, path in r.get("entries", []):
                self.chain.snap.set(path, (mode, oid) if oid else None)
        self.pending_file.rewrite(self.pending)

        self.rlog_file = RecordFile(os.path.join(self.pb_dir, "regionlog.cborl"))
        self.rlog = self.rlog_file.read_all()

        self.outbox: list = self.chain.outbox()
        self.acked_mseq = self.outbox[0].mseq - 1 if self.outbox else self.chain.mseq
        self.sent: dict = {}  # mseq -> bid（已发出、未确认）
        self.acked_set: set = set()
        self.ack_write = None
        self.need_token: set = {e.mseq for e in self.outbox}
        self.hold_until = 0.0

        self.conn: Conn | None = None
        self.conn_state = "offline"
        self.offline_since = time.time()
        self.welcome = None
        self.sync_mode, self.manual = "site", []
        self.tier = self.cfg.get("tier", "free")
        self.params = dict(proto.TIERS_DEFAULT.get(self.tier, proto.TIERS_DEFAULT["free"]))
        self.bucket = TokenBucket(self.params["bundle_rate"], self.params["bundle_cap"])
        self.head_seq = 0
        self.slot = {"ok": None}
        self.frozen = None
        self.lease_ttl = 90
        self.lease_renew = 30

        self.local_leases: dict = {}  # path -> {lane: mode}
        self.server_leases: dict = {}  # target -> {"id", "path", "lanes": set}
        self.to_release: list = []
        self.remote_leases: dict = {}  # lease id -> view
        self.conflicts: dict = {}
        self.notices: list = []
        self.inbox: dict = {}  # lane -> [消息]
        self.lane_seq: dict = {}
        self.lane_cursor: dict = {}
        self.reorder: dict = {}
        self.pulling = False
        self.sync_cache: dict = {}

        self.last_flush = 0.0
        self.last_scan = time.monotonic()
        self.head_marker = self.git.head_marker()
        self.last_head_poll = time.monotonic()
        self.work_lock = asyncio.Lock()
        self.idle_after = time.monotonic()+2
        self.auto_changes=[]
        self.flushing = False
        self.stop_event = None
        self.token = secrets.token_hex(16)
        self.ipc_server = None
        self.backoff = self.cfg["backoff_min"]

    # ------------------------------------------------------------ 杂项

    def window(self) -> float:
        return max(float(self.params.get("window", 2.0)), float(self.cfg.get("window") or 0))

    def notice(self, kind: str, text: str, lane=None, **extra):
        n = {"t": round(time.time(), 3), "kind": kind, "text": text, **extra}
        self.notices.append(n)
        self.notices = self.notices[-50:]
        lanes = [lane] if lane else list(self.inbox.keys()) or []
        for ln in lanes:
            self.inbox.setdefault(ln, []).append(n)
            self.inbox[ln] = self.inbox[ln][-20:]

    def take_inbox(self, lane: str) -> list:
        self.inbox.setdefault(lane, [])
        msgs, self.inbox[lane] = self.inbox[lane], []
        return msgs

    def save_state(self):
        write_json(self.state_path, self.state)

    async def in_git(self, fn, *a):
        return await asyncio.get_running_loop().run_in_executor(self.gx, fn, *a)

    async def in_read(self, fn, *a):
        return await asyncio.get_running_loop().run_in_executor(self.rx, fn, *a)

    @property
    def online(self) -> bool:
        return self.conn_state == "online" and self.conn is not None

    async def send(self, msg: dict) -> bool:
        if not self.online:
            return False
        try:
            await self.conn.send(msg)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ 运行

    async def run(self):
        self.stop_event = asyncio.Event()
        self.ipc_server = await asyncio.start_server(self.ipc_client, "127.0.0.1", 0)
        port = self.ipc_server.sockets[0].getsockname()[1]
        write_json(os.path.join(self.pb_dir, "daemon.json"),
                   {"port": port, "token": self.token, "pid": os.getpid(), "machine": self.machine})
        tasks = [asyncio.create_task(x) for x in (self.net_loop(), self.flush_loop(), self.renew_loop(),
                                                  self.ping_loop())]
        await self.stop_event.wait()
        for t in tasks:
            t.cancel()
        if self.conn:
            await self.conn.close()
        self.ipc_server.close()
        self.save_state()
        try:
            os.unlink(os.path.join(self.pb_dir, "daemon.json"))
        except OSError:
            pass
        self.gx.shutdown(wait=True)
        self.rx.shutdown(wait=True)
        self.git.close()
        self.rgit.close()
        self.chain_lock.release()

    # ------------------------------------------------------------ 网络（PBD-7）

    async def net_loop(self):
        while True:
            if not self.feat.on("sync"):   # PB-91：步同步没开就不连协调服务，步只记在本机
                self.conn_state = "sync_off"
                await asyncio.sleep(1)
                continue
            self.conn_state = "connecting"
            conn = Conn(self.cfg["server"], self.priv, self.on_message)
            try:
                w = await conn.connect(timeout=3)
                spk = bytes(w["server_pk"]).hex()
                if self.state.get("server_pk") and self.state["server_pk"] != spk:
                    self.notice("server_key", "服务器公钥变了，拒绝连接（PBD-9-4）")
                    await conn.close()
                    raise ConnectionError("server key mismatch")
                self.state["server_pk"] = spk
                self.welcome = w
                self.lease_ttl = w.get("lease_ttl", 90)
                self.lease_renew = w.get("lease_renew", 30)
                skew = float(w.get("time", time.time())) - time.time()
                if abs(skew) > 300:
                    self.notice("clock", f"本机时间与服务器相差 {int(skew)} 秒，请校时（不影响功能）")
                self.conn = conn
                await self.subscribe()
                self.conn_state = "online"
                self.backoff = self.cfg["backoff_min"]
                await self.after_connect()
                await conn.closed.wait()
            except asyncio.CancelledError:
                await conn.close()
                raise
            except Exception as e:
                log.info("connect failed: %s", e)
            self.conn = None
            if self.conn_state == "online":
                self.offline_since = time.time()
            self.conn_state = "offline"
            self.sent.clear()
            self.need_token |= {e.mseq for e in self.outbox}
            if not self.feat.on("sync"):
                continue
            delay = self.backoff * random.uniform(0.8, 1.2)
            self.backoff = min(self.backoff * 2, self.cfg["backoff_max"])
            await asyncio.sleep(delay)

    async def subscribe(self):
        from pathlib import Path
        settings = Path(self.git.top)/".pb"/"manual"
        extra=None
        if settings.resolve()==settings and settings.is_file() and settings.stat().st_size<=4096:
            extra=[x.strip() for x in settings.read_text(encoding="utf-8-sig").splitlines() if x.strip() and not x.startswith("#")]
        st = self.state
        r = await self.conn.request({"t": "subscribe","manual":extra,"content_version":2, "region": self.region,
                                     "since": [st["epoch"], st["applied_seq"]],
                                     "h": bytes.fromhex(st["applied_h"]),
                                     "patches": True}, timeout=5)
        if r.get("t") != "sub_ok":
            raise ConnectionError(r.get("error", "subscribe failed"))
        self.sync_mode, self.manual = r.get("sync_mode","site"), r.get("manual",[])
        self.tier = r["tier"]
        self.params = r["params"]
        self.params["patches"]=r.get("content_version")==2 and self.params["patches"]
        self.bucket.rate = float(self.params["bundle_rate"])
        self.bucket.capacity = float(self.params["bundle_cap"])
        self.slot = r["slot"]
        if not self.slot.get("ok"):
            self.notice("slot", "区域空位已满，暂时只能只读同步", holders=self.slot.get("holders", []))
        self.head_seq = r["head"][1]
        if r["reset"]:
            self.notice("reset", "服务器日志与本地记录不一致（纪元变化或日志被改），从头重新接收")
            st["applied_seq"], st["applied_h"] = 0, O.ZERO32.hex()
            self.reorder.clear()
        st["epoch"] = r["head"][0]
        now = time.time()
        self.remote_leases = {lv["id"]: dict(lv, seen=now) for lv in r.get("leases", [])
                              if lv["holder"] != self.machine}
        self.conflicts.clear()
        for c in r.get("conflicts", []):
            self.add_conflict(c)
        for a in r.get("areas", []):
            if a["machine"] == self.machine:
                if self.state["area"].get("synced") or self.state["area"]["last_change"] == 0:
                    # 服务器为准：本机状态丢了（重装、换目录）时从服务器恢复
                    self.state["area"].update(globs=a["globs"], last_change=a["last_change"], synced=True)
            else:
                self.areas[a["machine"]] = a

    async def after_connect(self):
        # 离线期间只在本机生效的租约补申请；离线时释放的补发
        if self.to_release:
            ids, self.to_release = self.to_release, []
            await self.send({"t": "lease.release", "id": self.conn.next_id(), "region": self.region, "ids": ids})
        want = {}
        for path, lanes in self.local_leases.items():
            tgt = O.file_cell(path)
            if tgt not in self.server_leases:
                mode = "exclusive" if "exclusive" in lanes.values() else "shared"
                want[tgt] = {"target": tgt, "path": path, "mode": mode}
        if want:
            asyncio.create_task(self.acquire_server(list(want.values()), 5.0))
        if not self.state["area"].get("synced"):
            asyncio.create_task(self.push_area())
        asyncio.create_task(self.send_history())   # PBD-30
        links, self.state["pending_links"] = self.state["pending_links"], []
        for ln in links:
            await self.send({"t": "git.link", "region": self.region, **ln})
        self.save_state()
        self.pump()

    def on_message(self, m: dict):
        t = m.get("t")
        if t == "push":
            self.accept_push(m)
        elif t == "bundle.ack":
            self.on_ack(m)
        elif t == "conflict.event" and m["region"] == self.region:
            self.add_conflict(m["conflict"])
        elif t == "task.notice" and m["region"] == self.region:
            self.notice("task",m["text"])
        elif t == "area":
            self.areas[m.get("machine")] = {k: m.get(k) for k in ("machine", "globs", "last_change")}
        elif t == "bundle.nack":
            asyncio.get_running_loop().create_task(self.on_nack(m))
        elif t == "batch":
            for it in m.get("items", []):
                self.accept_push(it)
            self.pulling = False
            self.head_seq = max(self.head_seq, m.get("head", [0, 0])[1])
            self.maybe_pull()
        elif t == "gap":
            self.pulling = False
            self.maybe_pull(force=True)
        elif t == "lease.changed":
            self.on_lease_changed(m)
        elif t == "lease.violated":
            self.notice("over_lease", f"有机器在 seq {m.get('seq')} 改了本机租约里的格子", by=m.get("by"),
                        cells=m.get("cells"))
        elif t == "slot.lost":
            self.slot = {"ok": False}
            self.notice("slot_lost", "本机的空位被顶替，可以继续离线记账，但不能上传，直到重新拿到空位")
        elif t == "checkpoint":
            self.on_checkpoint(m)
        elif t == "bye":
            r = m.get("reason")
            self.notice("bye", f"服务器断开：{r}")
            if r == "revoked":
                self.frozen = "revoked"

    # ------------------------------------------------------------ 发件箱（PBD-6）

    @property
    def uploading(self) -> bool:
        return self.online and not self.frozen and self.slot.get("ok") is not False

    async def _send_many(self, msgs: list):
        for m in msgs:
            if not await self.send(m):
                break

    def pump(self):
        if not self.uploading:
            return
        now = time.monotonic()
        if now < self.hold_until:
            asyncio.get_running_loop().call_later(self.hold_until - now + 0.01, self.pump)
            return
        msgs = []
        for e in self.outbox:
            if e.mseq in self.sent:
                continue
            if len(self.sent) >= MAX_INFLIGHT:
                break
            if e.mseq in self.need_token:
                ok, wait = self.bucket.take()
                if not ok:
                    asyncio.get_running_loop().call_later(min(wait, 5.0) + 0.01, self.pump)
                    break
                self.need_token.discard(e.mseq)
            self.sent[e.mseq] = e.bid
            # 负数 id：不会与 Conn.request 的正数请求号相撞
            msg = {"t": "bundle.put", "id": -e.mseq, "region": self.region, "b": e.meta_b, "sig": e.sig,
                   "steps": e.steps}
            if e.patch is not None and self.params.get("patches"):
                from pbcore import content
                if self.sync_mode=="site" or all(content.allowed(p,self.sync_mode,self.manual) for p in content.decode(e.patch)):
                    msg["patch"] = e.patch
            msgs.append(msg)
        if msgs:
            asyncio.get_running_loop().create_task(self._send_many(msgs))

    def unsent(self) -> bool:
        return any(e.mseq not in self.sent for e in self.outbox)

    def on_ack(self, m: dict):
        mseq = m.get("mseq")
        entry = next((e for e in self.outbox if e.mseq == mseq), None)
        if entry is None:
            return
        self.sent.pop(mseq, None)
        seq, h = m["seq"], bytes(m["h"])
        self.head_seq = max(self.head_seq, seq)
        rec = self.make_record(seq, h, self.machine, self.cfg.get("name", ""), entry.meta, entry.steps,
                               m.get("notes", {}), m.get("time", time.time()), own=True)
        self.place(rec, entry.bid)
        for c in m.get("conflicts", []):
            self.add_conflict(c)
        self.acked_set.add(mseq)
        done = []
        while self.outbox and self.outbox[0].mseq in self.acked_set:
            e = self.outbox.pop(0)
            self.acked_set.discard(e.mseq)
            self.acked_mseq = e.mseq
            done.append(e)
        if done:
            # ----2026-12-18 23:40 等待回执引用落盘 BH-76s
            self.ack_write=asyncio.get_running_loop().run_in_executor(self.gx, self.chain.mark_acked, done[-1].commit)
            # ----2026-12-18 23:40 等待回执引用落盘 BH-76e

    async def on_nack(self, m: dict):
        mseq = m.get("mseq")
        reason = m.get("reason")
        if mseq not in self.sent:
            return  # 已经改写或重发过
        if reason == "pool_full":
            self.pool_until=m["until"]
            self.hold_until=time.monotonic()+max(1,min(60,m["until"]-time.time()))
            self.sent.clear()
            self.notice("pool_full","流量池已满，下次补充时间 "+time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(m["until"])))
            self.pump()
            return
        if reason == "rate":
            # PBD-6-2：改写尾部，步放回窗口，攒成更大的批
            wait = float(m.get("retry_after", 1.0))
            self.hold_until = time.monotonic() + wait
            self.bucket.tokens = 0
            for k in [k for k in self.sent if k >= mseq]:
                self.sent.pop(k, None)
            self.need_token = {k for k in self.need_token if k < mseq}
            steps = await self.in_git(self.chain.rewind, mseq)
            self.outbox = [e for e in self.outbox if e.mseq < mseq]
            self.pending = [{"sb": s, "entries": [], "lane": "rewound"} for s in steps] + self.pending
            self.pending_file.rewrite(self.pending)
            self.notice("rate", f"被限流，{len(steps)} 步退回窗口，{wait:.1f} 秒后合并重发")
        elif reason == "gap":
            expect = int(m.get("expect", mseq))
            self.sent.clear()
            if expect <= self.acked_mseq:
                # 服务器缺了已确认的批（例如从备份恢复）：从影子链补发（PBG-30-1）
                older = await self.in_git(self.chain.entries_from, expect)
                known = {e.mseq for e in self.outbox}
                self.outbox = [e for e in older if e.mseq not in known] + self.outbox
                self.outbox.sort(key=lambda e: e.mseq)
                self.acked_mseq = expect - 1
                self.need_token |= {e.mseq for e in older}
            self.pump()
        elif reason in ("fork", "frozen"):
            self.frozen = reason
            self.sent.clear()
            self.notice("fork", "服务器判定本机的批链分叉，已冻结上传：请在站内吊销重复的设备（PBG-18-2）")
        elif reason == "no_slot":
            self.sent.clear()
            self.slot = {"ok": False}
            self.notice("slot", "没有空位，批留在发件箱")
        else:
            self.sent.clear()
            self.frozen = f"nack:{reason}"
            self.notice("nack", f"服务器拒收：{reason} {m.get('detail', '')}")

    # ------------------------------------------------------------ 接收（PBD-9）

    def make_record(self, seq, h, machine, name, meta, steps, notes, t_server, own=False) -> dict:
        objs = []
        for s in steps:
            try:
                objs.append(cbor.loads(bytes(s)))
            except cbor.CBORError:
                objs.append({})
        files = []
        for o in objs:
            for f in o.get("files", []) or []:
                if isinstance(f, dict):
                    files.append({k: f.get(k) for k in ("path", "op", "add", "del", "mod") if k in f}
                                 | {k: bytes(f[k]).hex() for k in ("before","after") if f.get(k)})
        return {"seq": seq, "h": h, "machine": machine, "name": name, "own": own, "mseq": meta.get("mseq"),
                "base_seq": meta.get("base_seq", 0), "intents": [o.get("intent", "") for o in objs],
                "files": files, "notes": notes or {}, "t_server": t_server}

    def accept_push(self, m: dict):
        try:
            seq = int(m["seq"])
            if seq <= self.state["applied_seq"]:
                return
            pk = bytes(m["pk"])
            machine = m["machine"]
            pinned = self.state["peers"].get(machine)
            if pinned and pinned != pk.hex():
                self.notice("peer_key", f"机器 {machine} 的公钥变了，拒收它的批（PBG-27-2）", machine=machine)
                return
            patch = m.get("patch")
            cb = O.check_bundle(bytes(m["b"]), bytes(m["sig"]), [bytes(s) for s in m["steps"]], pk,
                                patch=bytes(patch) if patch is not None else None)
            if cb.meta.get("region") != self.region or cb.meta.get("machine") != machine:
                return
            if not pinned:
                self.state["peers"][machine] = pk.hex()
        except (O.ObjError, KeyError, TypeError, ValueError) as e:
            self.notice("bad_push", f"推送验签失败，已丢弃：{e}")
            return
        own = machine == self.machine
        rec = self.make_record(seq, bytes(m["h"]), machine, m.get("name", ""), cb.meta, cb.steps,
                               m.get("notes", {}), m.get("t_server", 0), own=own)
        rec["patch"] = patch is not None
        if patch and not own:
            rec["payload"] = patch
        self.head_seq = max(self.head_seq, seq)
        self.place(rec, cb.bid)

    def place(self, rec: dict, bid: bytes):
        seq = rec["seq"]
        if seq <= self.state["applied_seq"]:
            return
        rec["bid"] = bid
        self.reorder[seq] = (rec, bid)
        advanced = False
        while self.state["applied_seq"] + 1 in self.reorder:
            r, b = self.reorder.pop(self.state["applied_seq"] + 1)
            prev_h = bytes.fromhex(self.state["applied_h"])
            expect = O.log_hash(prev_h, r["seq"], b)
            if expect != bytes(r["h"]):
                self.notice("log_hash", f"seq {r['seq']} 的日志哈希与本地重算不一致（PBG-27-3）", seq=r["seq"])
                r.pop("payload",None)
            self.idle_after=time.monotonic()+2
            self.rlog.append(r)
            self.rlog_file.append(r)
            self.state["applied_seq"] = r["seq"]
            self.state["applied_h"] = bytes(r["h"]).hex()
            advanced = True
        if advanced:
            self.save_state()
        if self.reorder:
            self.maybe_pull()

    def maybe_pull(self, force=False):
        if not self.online or (self.pulling and not force):
            return
        if not self.reorder and self.head_seq <= self.state["applied_seq"] and not force:
            return
        self.pulling = True
        asyncio.get_running_loop().create_task(self.send({"t": "pull", "id": self.conn.next_id(),
                                                          "region": self.region,
                                                          "since": self.state["applied_seq"], "limit": 500}))

    def on_lease_changed(self, m: dict):
        now = time.time()
        for lv in m.get("leases", []):
            if m["op"] == "acquire":
                if lv.get("holder") != self.machine:
                    self.remote_leases[lv["id"]] = dict(lv, seen=now)
            else:
                self.remote_leases.pop(lv["id"], None)
                if lv.get("holder") == self.machine and m["op"] in ("force", "expire"):
                    for tgt, sl in list(self.server_leases.items()):
                        if sl["id"] == lv["id"]:
                            self.server_leases.pop(tgt)
                    if m["op"] == "force":
                        self.notice("lease_forced", f"本机在 {lv.get('path')} 上的租约被强制释放", by=m.get("by"))

    def on_checkpoint(self, m: dict):
        spk = self.state.get("server_pk")
        body = cbor.dumps([m["region"], m["epoch"], m["seq"], bytes(m["h"])])
        if not spk or not O.verify(bytes.fromhex(spk), bytes(m["sig"]), body):
            self.notice("checkpoint", "检查点签名不对，已忽略")
            return
        mine = next((r for r in self.rlog if r["seq"] == m["seq"]), None)
        if mine and bytes(mine["h"]) != bytes(m["h"]):
            self.notice("checkpoint", f"服务器对 seq {m['seq']} 给出了不同的日志哈希，已保存签名证据",
                        evidence=bytes(m["sig"]).hex())
        self.state["last_checkpoint"] = {"seq": m["seq"], "epoch": m["epoch"], "h": bytes(m["h"]).hex(),
                                         "sig": bytes(m["sig"]).hex()}

    def add_conflict(self, c: dict):
        cid = bytes(c["id"]).hex() if isinstance(c.get("id"), (bytes, bytearray)) else str(c.get("id"))
        current = self.conflicts.get(cid,{})
        if c.get("state") == "closed":
            self.conflicts.pop(cid,None)
            self.notice("resolved","双方已确认处理冲突",cid=cid)
            return
        if not current or current.get("discussion") != c.get("discussion"):
            self.notice("conflict","先做 Git 三方合并预检；有冲突时与对方协商，让出重叠更新后再确认。",cid=cid,
                        discussion=c.get("discussion",{}))
        self.conflicts[cid] = {**current, **{k: (v.hex() if isinstance(v, (bytes, bytearray)) else v) for k, v in c.items()}}

    # ------------------------------------------------------------ 统合窗口（PBD-5）

    async def flush_loop(self):
        tick = 0.02
        while True:
            await asyncio.sleep(tick)
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("flush failed")
                await asyncio.sleep(1)

    async def tick(self):
        now = time.monotonic()
        if now - self._feat_t >= 1.0:
            self._feat_t = now
            await self.check_features()
        scan_due = now - self.last_scan >= float(self.cfg["scan_interval"])
        if self.work_lock.locked():
            return
        if (self.online and not self.pending and not self.local_leases and not self.flushing and now>=self.idle_after
                and self.state["applied_seq"]>self.state.get("written_seq",0)):
            async with self.work_lock:
                from .apply import drain
                self.auto_changes=(self.auto_changes+await self.in_git(drain,self))[-300:]
                await self.report_conflicts()
                self.save_state()
        if (self.pending or scan_due) and not self.flushing:
            if self.uploading:
                ready = (now - self.last_flush >= self.window() and not self.unsent()
                         and now >= self.hold_until)
            else:
                ready = now - self.last_flush >= max(self.window(), float(self.cfg["offline_flush"]))
            if ready:
                token = False
                if self.uploading:
                    ok, _ = self.bucket.take()
                    if not ok:
                        return
                    token = True
                # ----2026-12-18 23:35 避免扫描吞掉并发声明的步 BH-74s
                if scan_due:
                    async with self.work_lock:
                        await self.flush(True,token)
                else:
                    await self.flush(False,token)
                # ----2026-12-18 23:35 避免扫描吞掉并发声明的步 BH-74e
        marker = self.git.head_marker()
        if marker != self.head_marker or (marker is None and now - self.last_head_poll > 5):
            self.head_marker = marker
            self.last_head_poll = now
            await self.link_head()

    async def check_features(self):
        """PB-91：开关变了就提醒；步同步关掉时断开连接。PB-92：每天最多查一次更新。"""
        on = tuple(features.summary(self.feat.get())["on"])
        if self._feat_migr:
            self._feat_migr = False
            self.notice("features", "0.5.0 起步同步等属于高级功能；本项目此前已接入，已在用的功能沿用开启。"
                                    "请操作员用 pb feature list 核对，不需要的用 pb feature disable <名> 关闭")
        if on != self._feat_on:
            self._feat_on = on
            self.notice("features", f"高级功能已变更，现在开启：{'、'.join(on) or '无'}")
        if self.conn is not None and "sync" not in on:
            await self.conn.close()
        if update.due():
            loop = asyncio.get_running_loop()
            fut = loop.run_in_executor(None, update.check)
            fut.add_done_callback(lambda f: self._update_notice(f))

    def _update_notice(self, f):
        try:
            res = f.result()
        except Exception:
            return
        text = update.reminder_once(res)
        if text:
            self.notice("update", text)

    async def flush(self, scan: bool, token: bool):
        self.flushing = True
        try:
            take, size = [], 0
            for r in self.pending:
                n = len(r["sb"]) + 40
                if take and size + n > BUNDLE_BUDGET:
                    break
                take.append(r)
                size += n
            exclude = None
            if scan:
                # ----2026-12-18 11:25 全量扫描的排除表改到扫描前一刻再取，避免把刚声明的路径算成未声明改动 PBL-7s
                ntake = len(take)

                def exclude():
                    # 在 git 线程里扫描前一刻再取：此前刚声明的路径也要排除（PBL-7）
                    pend = list(self.pending)[ntake:]
                    rest = {e[2] for r in pend for e in r.get("entries", [])}
                    return sorted(set(list(self.local_leases)) | rest)
                # ----2026-12-18 11:25 全量扫描的排除表改到扫描前一刻再取，避免把刚声明的路径算成未声明改动 PBL-7e

                self.last_scan = time.monotonic()
            steps = [bytes(r["sb"]) for r in take]
            entries = [tuple(e) for r in take for e in r.get("entries", [])]
            und = self.lane_seq.get("undeclared", 0) + 1
            send_content = self.params.get("patches", True)
            base_seq = self.state["applied_seq"]

            def work():
                self.chain.stage(entries)
                patch = self.make_patch(entries) if send_content else None
                return self.chain.build(steps, base_seq, scan_exclude=exclude, patch=patch,
                                        undeclared_lane_seq=und)

            entry, extra = await self.in_git(work)
            self.pending = self.pending[len(take):]
            self.pending_file.rewrite(self.pending)
            self.last_flush = time.monotonic()
            if extra is not None:
                self.lane_seq["undeclared"] = und
            if entry is None:
                if token:
                    self.bucket.refund()
                return
            self.outbox.append(entry)
            if not token:
                self.need_token.add(entry.mseq)
            self.pump()
        finally:
            self.flushing = False

    def make_patch(self, entries: list):
        """同步补丁段（PBO-5-3）：上一个影子 tree 到本批内容的 diff。git 工作线程里调用。"""
        from pbcore import content
        patches = {}
        size = 0
        last = {}
        for mode, oid, path in entries:
            last[path] = oid
        for path, oid in last.items():
            old = self.git.tree_entry(self.chain.tree, path)
            old_b = old[1] if old else None
            if path in self.seed_paths:   # PB-87：首次导入，改前为空
                self.seed_paths.discard(path)
                old_b = None
            new_b = self.git.read_blob(oid) if oid else None
            if (old_b and b"\0" in old_b[:8000]) or (new_b and b"\0" in new_b[:8000]):
                continue
            if not content.allowed(path,self.sync_mode,self.manual):
                continue
            total = sum(len(v or b"") for v in (old_b,new_b))
            if total + size > content.LIMIT - 131072:
                continue
            if self.feat.on("secretscan") and (secretscan.name_hit(path) or any(rule.search((v or b"").decode("utf8","replace"))
                    for _,rule in secretscan.CONTENT_RULES for v in (old_b,new_b))):
                self.notice("secret", f"{path} 疑似含密钥，只同步元数据", path=path)
                continue
            size += total
            patches[path] = [old_b,new_b]
        return stepcap.pack_patch(patches)

    async def send_history(self):
        """PBD-30：每个仓库第一次看到某个 HEAD 时上报往期历史，发完记下，不重发。"""
        sent = self.state.setdefault("history_sent", {})
        repos = list(self.git.children.items()) if self.git.children else [("", self.git)]
        for name, g in repos:
            head = await self.in_git(g.head)
            if not head or sent.get(name) == head:
                continue
            hist = await self.in_git(g.history, 300)
            ok = True
            for i in range(0, len(hist), 100):
                part = [dict(c, author=privacy.scrub_text(c["author"], 100), subject=privacy.scrub_text(c["subject"], 120))
                        for c in hist[i:i + 100]]
                if not await self.send({"t": "git.history", "region": self.region, "repo": name, "commits": part}):
                    ok = False
                    break
            if ok:
                sent[name] = head
                self.save_state()

    async def link_head(self):
        if self.git.children:
            heads=self.state.setdefault("repo_heads",{})
            for name,child in self.git.children.items():
                current=await self.in_git(child.head)
                if current and heads.get(name)!=current:
                    for cid in await self.in_git(child.new_commits,heads.get(name),current):
                        info=await self.in_git(child.commit_info,cid)
                        info.update(author=privacy.scrub_text(info["author"],100),mseq_from=0,mseq_to=0,repo=name,
                                    subject=privacy.scrub_text(info.get("subject",""),120))
                        if not await self.send({"t":"git.link","region":self.region,**info}):
                            self.state["pending_links"].append(info)
                    heads[name]=current
                    self.save_state()
            return
        old_head = self.state.get("last_head")

        def work():
            # PBG-33-1：先把外部 git 操作带来的变化对齐进影子 index，再挂接新提交
            op = self.chain.follow_head(old_head, self.git.head())
            sb = None
            if op and old_head:
                n = self.lane_seq.get("git", 0) + 1
                self.lane_seq["git"] = n
                text = {"ff": "git 快进", "back": "git 回退", "switch": "git 切换", "rewrite": "git 改写历史", "init": "git"}[op["op"]]
                sb = O.encode_step(stepcap.make_step("git_op", f"{text}：{op.get('branch') or op['new'][:10]}", [],
                                                     lane_seq=n, t=int(time.time() * 1000), git=op))
            return op, sb, self.chain.link_commits(old_head, self.state.get("last_link_mseq", 0))

        op, sb, (head, links, last) = await self.in_git(work)
        if sb:
            rec = {"sb": sb, "entries": [], "lane": "git"}
            self.pending.append(rec)
            self.pending_file.append(rec)
            if op.get("rewritten"):
                self.notice("git_rewrite", "HEAD 非快进移动（rebase / reset / force push），已记一条改写事件（PBG-33-10）",
                            old=op["old"], new=op["new"])
        self.state["last_head"] = head
        self.state["last_link_mseq"] = last
        for ln in links:
            if not await self.send({"t": "git.link", "region": self.region, **ln}):
                self.state["pending_links"].append(ln)
        self.save_state()

    # ------------------------------------------------------------ 租约（PBD-8）

    async def acquire_server(self, items: list, timeout: float):
        try:
            r = await self.conn.request({"t": "lease.acquire", "region": self.region, "items": items,
                                         "ttl": self.lease_ttl}, timeout=timeout)
        except Exception:
            return None
        out = []
        for it in r.get("items", []):
            if it.get("granted"):
                lanes = set()
                for path, ls in self.local_leases.items():
                    if O.file_cell(path) == it["target"]:
                        lanes |= set(ls)
                self.server_leases[it["target"]] = {"id": it["id"], "path": it.get("path"), "lanes": lanes}
            out.append(it)
        return out

    async def renew_loop(self):
        while True:
            await asyncio.sleep(self.lease_renew)
            if self.online and self.server_leases:
                ids = [v["id"] for v in self.server_leases.values()]
                try:
                    r = await self.conn.request({"t": "lease.renew", "region": self.region, "ids": ids,
                                                 "ttl": self.lease_ttl}, timeout=5)
                except Exception:
                    continue
                ok = set(r.get("renewed", []))
                for tgt in [t for t, v in self.server_leases.items() if v["id"] not in ok]:
                    self.server_leases.pop(tgt)

    async def ping_loop(self):
        while True:
            await asyncio.sleep(float(self.cfg["ping_interval"]))
            await self.send({"t": "ping"})

    def remote_hits(self, path: str) -> list:
        cell = O.file_cell(path)
        now = time.time()
        out = []
        for lv in self.remote_leases.values():
            tgt = lv.get("target", "")
            if tgt == cell or (tgt.startswith("g:") and globs.match(tgt[2:], path)):
                left = lv.get("expires_in", 0) - (now - lv.get("seen", now))
                if left <= 0:
                    continue
                out.append({"path": path, "holder": lv.get("holder"), "mode": lv.get("mode"),
                            "expires_in": round(left, 1), "maybe_stale": not self.online})
        return out

    # ------------------------------------------------------------ 操作（PBD-2）

    async def op_declare(self, lane: str, intent: str = "", files=(), mode: str = "exclusive", **_):
        t0 = time.perf_counter()
        mode = "shared" if mode == "shared" else "exclusive"
        paths = [p for p in (privacy.safe_rel_path(x) for x in files) if p]
        local_conf, granted, remote, also = [], [], [], []
        outside = [p for p in paths if not self.in_area(p)]
        guard = self.feat.on("area_guard")   # PB-91：越界拦截关闭时只提醒
        if guard:
            paths = [p for p in paths if p not in outside]
        for p in paths:
            holders = {ln: md for ln, md in self.local_leases.get(p, {}).items() if ln != lane}
            clash = [ln for ln, md in holders.items() if md == "exclusive" or mode == "exclusive"]
            # ----2026-12-18 16:40 同一文件不再拒绝：只要不改到同一行就自动合并，只提醒 PBG-34-5s
            if clash:
                also.append({"path": p, "lanes": clash, "where": "local",
                             "note": "同机另一个 agent 也在改这个文件；只要不改到同一行就自动合并，改同一段前先商量"})
            # ----2026-12-18 16:40 同一文件不再拒绝：只要不改到同一行就自动合并，只提醒 PBG-34-5e
            self.local_leases.setdefault(p, {})[lane] = mode
            granted.append(p)
            remote += self.remote_hits(p)
        res = {"ok": True, "lane": lane, "granted": granted, "local_conflicts": local_conf,
               "remote_conflicts": remote, "also_editing": also, "state": self.conn_state}
        if outside and not guard:
            res["out_of_area"] = {"files": outside, "area": self.active_area(), "guard": False,
                                  "suggest": "这些文件不在你的工作区里（越界拦截没开，照常申请了租约）；改之前确认确实属于这一步"}
        elif outside:
            res["out_of_area"] = {"files": outside, "area": self.active_area(),
                                  "suggest": "这些文件不在你的工作区里，没有为它们申请租约。确实要改，先用 "
                                             "area_declare 声明工作区变化把它们包含进来，改完再声明一次改回去；"
                                             "每次声明之间有冷却"}
        if not self.online:
            res.update(mode="local_only", reason=self.conn_state)
        else:
            items = []
            for p in granted:
                tgt = O.file_cell(p)
                sl = self.server_leases.get(tgt)
                if sl:
                    sl["lanes"].add(lane)
                else:
                    items.append({"target": tgt, "path": p, "mode": mode})
            if items:
                r = await self.acquire_server(items, float(self.cfg["declare_timeout"]))
                if r is None:
                    res.update(mode="local_only", reason="server_timeout")
                else:
                    res["mode"] = "server"
                    for it in r:
                        for c in it.get("conflicts", []):
                            if c.get("holder") != self.machine:
                                remote.append({"path": it.get("path"), "holder": c.get("holder"),
                                               "mode": c.get("mode"), "expires_in": c.get("expires_in"),
                                               "granted": it.get("granted")})
            else:
                res["mode"] = "server"
        res["remote_conflicts"] = remote
        res["inbox"] = self.take_inbox(lane)
        res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return res

    async def op_commit(self, lane: str, intent: str = "", files=(), refs=(), resolves=(), done: bool = True,
                        kind: str = "edit", reverts=(), **_):
        t0 = time.perf_counter()
        n = self.lane_seq.get(lane, 0) + 1
        self.lane_seq[lane] = n
        paths = [p for p in (privacy.safe_rel_path(x) for x in files) if p]
        lease_ids = [self.server_leases[O.file_cell(p)]["id"] for p in paths
                     if O.file_cell(p) in self.server_leases]
        kind = kind if kind in O.STEP_KINDS and kind != "git_op" else "edit"
        rv = [bytes.fromhex(x) for x in reverts if isinstance(x, str) and len(x) == 64]
        if rv:
            kind = "revert"                                  # PBG-33-16

        def work():
            fl, entries, _ = stepcap.capture_files(self.git, self.chain.snap, paths)
            st = stepcap.make_step(kind, intent, fl, refs=refs, lease=lease_ids,
                                   resolves=[bytes.fromhex(x) for x in resolves if isinstance(x, str)],
                                   lane_seq=n, t=int(time.time() * 1000), reverts=rv)
            return fl, entries, O.encode_step(st)

        try:
            fl, entries, sb = await self.in_git(work)
        except O.ObjError as e:
            return {"ok": False, "error": str(e)}
        rec = {"sb": sb, "entries": [list(e) for e in entries], "lane": lane}
        outside = [p for p in paths if not self.in_area(p)]
        self.pending.append(rec)
        self.pending_file.append(rec)
        if done:
            self.release_lane(lane, paths or None)
        hint = await self.push_hint() if done else None
        return {"ok": True, "step": O.step_id(sb).hex(), "files": [{k: f[k] for k in ("path", "op", "add", "del",
                                                                                       "mod")} for f in fl],
                "pending": len(self.pending), "state": self.conn_state, "inbox": self.take_inbox(lane),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
                **({"out_of_area": {"files": outside, "area": self.active_area()}} if outside else {}),
                **({"push_hint": hint} if hint else {})}

    async def op_seed(self, lane: str = "seed", files=(), intent: str = "", **_):
        """PB-87：首次导入。把这些文件当成新增文件提交一步，补丁带完整内容（改前为空）。
        调用方（pb seed）负责分块、每块之后 sync_wait，保证一块一批、补丁不超限。"""
        paths = [p for p in (privacy.safe_rel_path(x) for x in files) if p][:60]
        if not paths:
            return {"ok": False, "error": "no_files"}
        def mark():
            for p in paths:
                self.chain.snap.set(p, None)
        await self.in_git(mark)
        self.seed_paths.update(paths)
        return await self.op_commit(lane, intent or "首次导入代码与手册", files=paths)

    async def collab_request(self, kind, args):
        if not self.feat.on("sync"):
            return features.off_reply("sync")
        if not self.online:
            return {"ok":False,"error":"offline","retry":True}
        try:
            return await self.conn.request({**args,"t":kind,"region":self.region},timeout=4)
        except (OSError,TimeoutError,ConnectionError,asyncio.TimeoutError):
            return {"ok":False,"error":"connection_lost","retry":True}

    async def op_smoke(self, lane, script="", result="pass", cmd="", ms=0, module="", **_):
        return await self.collab_request("smoke.report",dict(module=module,script=script,result=result,ms=ms,cmd=cmd))

    async def op_task(self, lane, action, task="", title="", desc="", range=None, **_):
        if not self.feat.on("tasks"):
            return features.off_reply("tasks")
        req = dict(action=action, task=task, title=title, desc=desc)
        if range is not None:
            req["range"] = list(range)
        return await self.collab_request("task.update", req)

    async def op_probe(self, lane, pairs=None, **_):        # PBD-31 / PBS-35：运行时探测
        if not self.feat.on("probe"):
            return features.off_reply("probe")
        return await self.collab_request("probe.report", dict(pairs=list(pairs or [])[:2000]))

    async def op_smoke_list(self, lane, module="", **_):     # PB-65：每个代码块最新两条冒烟记录
        return await self.collab_request("smoke.list", dict(module=module))

    async def op_negotiate(self, lane, cid, action, note="", **_):
        if not self.feat.on("negotiate"):
            return features.off_reply("negotiate")
        return await self.collab_request("conflict.negotiate",dict(cid=cid,action=action,note=note))

    def local_ignore_rules(self) -> dict:
        """PBG-33-8：机器级忽略规则只用来不上报本机文件；在 status 里列出来，提醒和团队的 .gitignore 不同。
        结果缓存 60 秒：status 要在 50 毫秒内返回，不能每次都起 git 子进程。"""
        c = getattr(self, "_ign_cache", None)
        if c and time.time() - c[0] < 60:
            return c[1]
        out = {}
        try:
            with open(os.path.join(self.git.git_dir, "info", "exclude"), encoding="utf-8", errors="replace") as f:
                n = sum(1 for l in f if l.strip() and not l.lstrip().startswith("#"))
            if n:
                out["info_exclude"] = n
        except OSError:
            pass
        rc, ex = self.git.run_rc("config", "core.excludesFile")
        if rc == 0 and ex.strip():
            out["global_excludes"] = True
        if out:
            out["note"] = "这些规则只在本机生效，团队只认仓库里的 .gitignore"
        self._ign_cache = (time.time(), out)
        return out

    def release_lane(self, lane: str, paths=None):
        for p in list(self.local_leases):
            if paths is not None and p not in paths:
                continue
            ls = self.local_leases[p]
            ls.pop(lane, None)
            if not ls:
                del self.local_leases[p]
        for tgt, sl in list(self.server_leases.items()):
            if paths is None or sl["path"] in paths:
                sl["lanes"].discard(lane)
            if not sl["lanes"] and (sl["path"] not in self.local_leases):
                self.server_leases.pop(tgt)
                if self.online:
                    asyncio.get_running_loop().create_task(self.send(
                        {"t": "lease.release", "id": self.conn.next_id(), "region": self.region,
                         "ids": [sl["id"]]}))
                else:
                    self.to_release.append(sl["id"])

    async def op_release(self, lane: str, files=None, **_):
        paths = [p for p in (privacy.safe_rel_path(x) for x in files) if p] if files else None
        self.release_lane(lane, paths)
        return {"ok": True}

    async def push_state(self, max_age: float = 20.0) -> dict:
        """PBD-33：本机算待推送，缓存 20 秒；在读线程池里跑，不占 git 写锁。"""
        t, r = self._push
        if r is None or time.monotonic() - t > max_age:
            try:
                r = await self.in_read(pushhint.check, self.git.top, self.pb_dir)
            except Exception as e:
                r = {"pending": False, "line": f"待推送：检查失败（{e}）", "remotes": [], "upstreams": [], "dirty": 0}
            self._push = (time.monotonic(), r)
        return r

    def push_cached(self, max_age: float = 20.0) -> dict:
        """不让 status、step_commit 等 git：过期就在后台刷新，这次先用上次的结果。"""
        t, r = self._push
        if r is None or time.monotonic() - t > max_age:
            if not getattr(self, "_push_task", None) or self._push_task.done():
                self._push_task = asyncio.ensure_future(self.push_state(0))
        return r or {"pending": False, "line": "待推送：正在检查，稍后再看 status 或运行 pb push-hint",
                     "remotes": [], "upstreams": [], "dirty": 0}

    async def push_hint(self) -> dict | None:
        """PB-94-3：有待推送内容时提醒；同样的内容 30 分钟内只提醒一次。"""
        r = self.push_cached(0)   # 每步都在后台重算，这次先用上次的结果
        if not r.get("pending"):
            return None
        k, t = self._push_hinted
        if k == pushhint.key(r) and time.monotonic() - t < 1800:
            return None
        self._push_hinted = (pushhint.key(r), time.monotonic())
        return {"text": r["line"], "remotes": r["remotes"], "upstreams": [u for u in r["upstreams"] if u.get("changed")],
                "dirty": r["dirty"], "note": "任务收尾时转告操作员，推送前按 git-collab 先列清单等操作员说「是」"}

    async def op_status(self, lane: str = "cli", **_):
        t0 = time.perf_counter()
        res = {
            "ok": True, "state": self.conn_state, "server": self.cfg["server"], "region": self.region,
            "machine": self.machine, "name": self.cfg.get("name", ""), "tier": self.tier,
            "sync_mode":self.sync_mode, "pool_until":getattr(self,"pool_until",0), "window": self.window(), "slot": self.slot, "frozen": self.frozen,
            "applied_seq": self.state["applied_seq"], "head_seq": self.head_seq,
            "outbox": len(self.outbox), "pending_steps": len(self.pending), "mseq": self.chain.mseq,
            "local_leases": [{"path": p, "lanes": ls} for p, ls in self.local_leases.items()],
            "server_leases": len(self.server_leases),
            "remote_leases": [{"path": lv.get("path"), "holder": lv.get("holder"), "mode": lv.get("mode"),
                               "maybe_stale": not self.online} for lv in self.remote_leases.values()],
            "conflicts": [c for c in self.conflicts.values() if c.get("state", "open") == "open"],
            "notices": self.notices[-10:],
            "area": dict(self.active_area_info()),
            "others_areas": list(self.areas.values()),
            "ignore_local": self.local_ignore_rules(),
            "offline_since": None if self.online else self.offline_since,
            "inbox": self.take_inbox(lane),
            "features": features.summary(self.feat.get()),
            "update": update.status_line(),
            "push": self.push_cached(),
        }
        res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return res

    async def report_conflicts(self):
        for report in list(self.state.get("reports",[]))[:20]:
            reply=await self.collab_request("conflict.report",report)
            if reply.get("retry"):
                break
            if reply.get("ok"):
                self.state["reports"].remove(report)
                self.save_state()

    async def op_pull(self, lane: str = "cli", **_):
        t0 = time.perf_counter()
        from .apply import drain
        busy = bool(self.pending or self.flushing or self.local_leases or (not self.online and self.work_lock.locked()))
        changes = [] if busy or self.state.get('written_seq',0)>=self.state['applied_seq'] else await self.in_git(drain,self)
        if not busy:
            changes=self.auto_changes+changes
            self.auto_changes=[]
            self.save_state()
            await self.report_conflicts()
        cur = self.lane_cursor.get(lane, 0)
        recs = [r for r in self.rlog if r["seq"] > cur and not r["own"]]
        self.lane_cursor[lane] = self.state["applied_seq"]
        latest = {}
        for r in self.rlog:
            for f in r["files"]:
                if f.get("path") and (not self.git.children or f["path"].partition("/")[0] in self.git.children):
                    latest[f["path"]] = (r, f)
        check = {p: rf for p, rf in latest.items() if not rf[0]["own"]}

        # ----2026-12-18 11:25 「已同步」核对加缓存、只等 30 毫秒，离线 pull 也在 50 毫秒内返回 PBD-7-1s
        cache = self.sync_cache

        def synced():
            # 结果按（路径，after，文件大小与修改时间）缓存，重复 pull 不再算 blob
            for p, (r, f) in list(check.items())[:500]:
                full = os.path.join(self.rgit.top, *p.split("/"))
                try:
                    stt = os.stat(full)
                    key = (f.get("after"), f.get("op"), stt.st_size, stt.st_mtime_ns)
                except OSError:
                    key = (f.get("after"), f.get("op"), None, None)
                hit = cache.get(p)
                if hit and hit[0] == key:
                    continue
                if f.get("op") == "D":
                    v = key[2] is None
                elif f.get("after") and key[2] is not None:
                    v = self.rgit.hash_file(p) == f["after"]
                else:
                    v = False
                cache[p] = (key, v)

        fut = asyncio.get_running_loop().run_in_executor(self.rx, synced)
        try:
            # 只读线程最多等 30 毫秒：离线也要 50 毫秒内返回（PBD-7-1），没算完的下次 pull 再给
            await asyncio.wait_for(asyncio.shield(fut), 0.03)
            partial = False
        except asyncio.TimeoutError:
            partial = True
        syn = {p: cache[p][1] for p in check if p in cache}
        # ----2026-12-18 11:25 「已同步」核对加缓存、只等 30 毫秒，离线 pull 也在 50 毫秒内返回 PBD-7-1e
        items = []
        for r in recs[-200:]:
            items.append({"seq": r["seq"], "machine": r["machine"],
                          "steps": [privacy.envelope(i, r.get("name") or r["machine"], r["seq"]) for i in r["intents"]],
                          "files": [{k: f.get(k) for k in ("path", "op", "add", "del", "mod")} for f in r["files"]],
                          "notes": r.get("notes", {})})
        res = {"ok": True, "mode": self.sync_mode, "deferred": busy, "changes": changes,
               "state": self.conn_state, "applied_seq": self.state["applied_seq"], "items": items,
               "synced": {p: {"seq": check[p][0]["seq"], "machine": check[p][0]["machine"], "synced": v}
                          for p, v in syn.items()}, "synced_partial": partial,
               "remote_leases": [{"path": lv.get("path"), "holder": lv.get("holder"), "mode": lv.get("mode")}
                                 for lv in self.remote_leases.values()],
               "conflicts": [c for c in self.conflicts.values() if c.get("state", "open") == "open"],
               "inbox": self.take_inbox(lane)}
        res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return res

    async def op_log(self, n: int = 20, **_):
        recs = self.rlog[-int(n):]
        out = [{"seq": r["seq"], "machine": r["machine"], "name": r.get("name"), "own": r["own"],
                "mseq": r.get("mseq"), "intents": r["intents"] if r["own"] else
                [privacy.envelope(i, r.get("name") or r["machine"], r["seq"]) for i in r["intents"]],
                "files": [f.get("path") for f in r["files"]], "notes": r.get("notes", {})} for r in recs]
        unacked = []
        for e in self.outbox:
            intents = []
            for s in e.steps:
                try:
                    intents.append(cbor.loads(bytes(s)).get("intent", ""))
                except cbor.CBORError:
                    pass
            unacked.append({"mseq": e.mseq, "commit": e.commit, "intents": intents, "sent": e.mseq in self.sent})
        return {"ok": True, "region_log": out, "unacked": unacked, "pending_steps": len(self.pending)}

    async def op_sync_wait(self, timeout: float = 10.0, seq: int = 0, **_):
        """测试与脚本用：等待待发步和发件箱清空，且已接收到 seq。"""
        end = time.monotonic() + float(timeout)
        while time.monotonic() < end:
            if not self.pending and not self.outbox and self.state["applied_seq"] >= int(seq) and not self.flushing:
                # ----2026-12-18 23:40 避免空队列提前返回 BH-76s
                if self.ack_write is not None:
                    if not self.ack_write.done():
                        await asyncio.sleep(0.02)
                        continue
                    self.ack_write.result()
                return {"ok": True, "applied_seq": self.state["applied_seq"], "mseq": self.chain.mseq}
                # ----2026-12-18 23:40 避免空队列提前返回 BH-76e
            await asyncio.sleep(0.02)
        return {"ok": False, "pending": len(self.pending), "outbox": len(self.outbox),
                "applied_seq": self.state["applied_seq"], "state": self.conn_state}

    async def op_ping(self, **_):
        return {"ok": True, "machine": self.machine, "pid": os.getpid()}

    async def op_shutdown(self, **_):
        asyncio.get_running_loop().call_later(0.05, self.stop_event.set)
        return {"ok": True}

    # ------------------------------------------------------------ 工作区（PB-50）

    def active_area(self) -> list:
        return self.state["area"]["globs"]

    def active_area_info(self) -> dict:
        a = self.state["area"]
        wait = max(0.0, self.cfg["area_cooldown"] - (time.time() - a["last_change"])) if a["last_change"] else 0.0
        return {"globs": a["globs"], "always": self.cfg["area_always"], "cooldown_left": round(wait, 1)}

    def in_area(self, path: str) -> bool:
        return any(globs.match(g, path) for g in list(self.active_area()) + list(self.cfg["area_always"]))

    async def push_area(self) -> dict:
        a = self.state["area"]
        if not self.online:
            return {"ok": True, "mode": "local_only"}
        try:
            r = await self.conn.request({"t": "area.set", "region": self.region, "globs": a["globs"]}, timeout=3)
        except Exception as e:  # 超时等：留到下次连上再报
            return {"ok": True, "mode": "local_only", "reason": str(e)}
        if r.get("ok"):
            a["synced"] = True
            a["last_change"] = r["area"].get("last_change", a["last_change"])
            self.save_state()
        return r

    async def op_area(self, lane: str = "cli", globs: list = None, **_):
        """PB-50：不带 globs 是查看；带 globs 是声明工作区变化（整组替换）。只看本机，不分 agent。"""
        a = self.state["area"]
        if globs is None:
            return {"ok": True, "area": self.active_area_info()}
        g = [x for x in globs if isinstance(x, str) and x.strip()]
        if not g:
            return {"ok": False, "error": "需要至少一个范围，例如 src/net/** 或 **"}
        if g == a["globs"]:
            return {"ok": True, "area": self.active_area_info(), "unchanged": True}
        now = time.time()
        wait = self.cfg["area_cooldown"] - (now - a["last_change"]) if a["last_change"] else 0
        if wait > 0:
            return {"ok": False, "error": "cooldown", "wait": round(wait, 1), "area": self.active_area_info(),
                    "suggest": f"工作区变化还在冷却中，{int(wait)} 秒后才能再声明"}
        old = dict(a)
        a.update(globs=g, last_change=now, synced=False)
        r = await self.push_area()
        if not r.get("ok"):
            a.clear()
            a.update(old)
            if r.get("area"):
                a.update(globs=r["area"]["globs"], last_change=r["area"]["last_change"], synced=True)
            self.save_state()
            return {"ok": False, "error": r.get("error"), "wait": r.get("wait"), "area": self.active_area_info()}
        gone = [p for p in self.local_leases if not self.in_area(p)]   # 缩小后，范围外的本机声明随之释放
        for ln in {ln for p in gone for ln in self.local_leases.get(p, {})}:
            self.release_lane(ln, gone)
        self.save_state()
        return {"ok": True, "area": self.active_area_info(), "mode": r.get("mode", "server")}

    OPS = {"area": op_area, "declare": op_declare, "commit": op_commit, "release": op_release, "status": op_status,
           "pull": op_pull, "log": op_log, "sync_wait": op_sync_wait, "ping": op_ping, "shutdown": op_shutdown,
           "smoke": op_smoke, "task": op_task, "negotiate": op_negotiate,
           "smoke_list": op_smoke_list, "seed": op_seed, "probe": op_probe}

    async def ipc_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    req = json.loads(line)
                    if not secrets.compare_digest(str(req.get("token", "")), self.token):
                        res = {"ok": False, "error": "bad_token"}
                    else:
                        fn = self.OPS.get(req.get("op"))
                        args = req.get("args") or {}
                        if fn is None:
                            res = {"ok": False, "error": "unknown_op"}
                        else:
                            args.setdefault("lane", "cli")
                            # ----2026-12-18 23:39 断线登记和查询不排在 Git 后面 BH-75s
                            if not self.online and req["op"] in ("declare","pull"):
                                res = await fn(self, **args)
                            elif req["op"] in ("pull","declare","commit"):
                                async with self.work_lock:
                                    res = await fn(self, **args)
                            else:
                                res = await fn(self, **args)
                            # ----2026-12-18 23:39 断线登记和查询不排在 Git 后面 BH-75e
                except Exception as e:
                    log.exception("ipc op failed")
                    res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                writer.write((json.dumps(res, ensure_ascii=False, default=_jsonable) + "\n").encode("utf-8"))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


def _jsonable(o):
    if isinstance(o, (bytes, bytearray)):
        return bytes(o).hex()
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def main(repo: str):
    logging.basicConfig(level=os.environ.get("PB_LOG", "WARNING"))
    d = Daemon(repo)
    try:
        asyncio.run(d.run())
    except KeyboardInterrupt:
        pass
