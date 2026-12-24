# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""协调服务端：WebSocket 协议、组提交、扇出、租约与空位调度（PBV-1 至 PBV-12）。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from pbcore import objects as O, proto, content, cbor
from pbcore.ratelimit import TokenBucket

from .store import Store, StoreError
from . import chat, member, ghapp, pools, image, linktoken, admin, thesis, comfy, compute

try:                                    # PBS-49：自建部署可选的连接检查，仓库里不带
    from . import site_guard
except ImportError:
    site_guard = None

log = logging.getLogger("pbserver")


def load_server_key(path: str):
    if os.path.exists(path):
        with open(path, "rb") as f:
            return O.priv_from_bytes(f.read())
    priv = O.Ed25519PrivateKey.generate()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(O.priv_bytes(priv))
    return priv




class Session:
    def __init__(self, hub: "Hub", ws: WebSocket):
        self.hub = hub
        self.ws = ws
        self.sid = os.urandom(8).hex()
        self.machine = None
        self.account = None
        self.name = ""
        self.pub = b""
        self.scope = None
        self.regions: dict = {}  # region -> {"patches", "tier", "buffer"}
        self.q: asyncio.Queue = asyncio.Queue()
        self.qbytes = 0
        self.gap_sent = False
        self.traffic = {}
        self.chat: set = set()   # 报告过聊天接收选项的区域（PBS-44-3）
        self.img_up = None       # 正在分片传的图（PBS-44-11）
        self.th_need: dict = {}  # 学术板：这次提交还缺的文件 {哈希: 字节数}（PBS-50）
        self.th_up = None
        self.closed = False

    def send(self, msg: dict, droppable: bool = False, region=None, seq=None, meter: bool = True) -> bool:
        if self.closed:
            return False
        data = proto.pack(msg)
        if droppable and self.qbytes + len(data) > self.hub.cfg["send_queue_bytes"]:
            if not self.gap_sent:
                self.gap_sent = True
                g = proto.pack({"t": "gap", "region": region, "from": seq})
                self.qbytes += len(g)
                self.q.put_nowait(g)
            return False
        key=msg.get("region") or region or next(iter(self.regions),None)
        if meter and key in self.regions:
            self.traffic[key]=self.traffic.get(key,0)+len(data)
        self.qbytes += len(data)
        self.q.put_nowait(data)
        return True

    async def sender(self):
        try:
            while True:
                data = await self.q.get()
                if data is None:
                    break
                await self.ws.send_bytes(data)
                self.qbytes -= len(data)
                if self.qbytes <= 0:
                    self.qbytes = 0
                    self.gap_sent = False
        except Exception:
            pass
        finally:
            self.closed = True

    def close_soon(self, reason: str):
        self.send({"t": "bye", "reason": reason})
        self.q.put_nowait(None)


class Hub:
    def __init__(self, db_path: str, cfg: dict, key_path: str):
        self.cfg = cfg
        self.priv = load_server_key(key_path)
        self.server_pk = O.pub_bytes(self.priv)
        self.store = Store(db_path, cfg, signer=lambda b: O.sign(self.priv, b))
        self.dbx = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pb-db")
        self.subs: dict = {}  # region -> set[Session]
        self.by_machine: dict = {}  # machine -> set[Session]
        self.p2p: dict = {}  # region -> {machine: Session}，开着点对点协作的在线设备（PB-99，锁定组织也在内）
        self.p2p_term: dict = {}  # region -> 选举轮次
        self.p2p_host: dict = {}  # region -> 现任主持（由主持自己公告）
        self.p2p_asked: dict = {}  # region -> 上次应请求重选的时间
        self.p2p_lock: dict = {}   # region -> 上一轮告诉设备的锁定状态（PBS-46-5）
        self.p2p_rate: dict = {}   # region -> [窗口开始, 条数]（PBS-46-3）
        self.last_seen: dict = {}  # machine -> 断开时间
        self.buckets: dict = {}
        self.put_q: asyncio.Queue | None = None
        self.tasks: list = []
        self.started = time.time()
        self.revoke_check = time.time()
        self.host_mode = bool(cfg.get("host_mode"))   # PB-99-13：协作主持在自己机器上跑的这一份
        self.group: set = set()   # 主持模式：本轮组员
        self.on_commit = None     # 主持模式：日志有新批时通知桥接
        self.snap_cache: dict = {}  # PBS-36：region -> (ver, snap, 生成时间)

    async def meter(self, region: str, n: int):
        """流量池（PB-76）。主持本机的协调服务不经过服务器，不计量。"""
        return 0 if self.host_mode else await self.db(pools.advance, self.store.db, region, n)

    def mute_for(self, region: str, machine: str):
        """PBS-42-7：两台设备连在谁那里，冲突单就由谁开，免得同一处开两张。"""
        if self.host_mode:
            return lambda m: m not in self.group or machine not in self.group
        ms = set(self.p2p.get(region, {})) if self.p2p_host.get(region) else set()
        return (lambda m: m in ms) if machine in ms else None

    async def db(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.dbx, fn, *args)

    # ------------------------------------------------------------ 生命周期

    async def startup(self):
        self.put_q = asyncio.Queue()
        self.started = time.time()
        await self.db(self.store.restart_grace, self.started)  # PBV-12
        self.tasks = [asyncio.create_task(x) for x in (() if self.host_mode else (self.maintenance(),))]
        self.tasks += [asyncio.create_task(self.committer()), asyncio.create_task(self.sweeper()),
                      asyncio.create_task(self.checkpointer()), asyncio.create_task(self.revoker())]

    async def shutdown(self):
        for regs in list(self.by_machine.values()):
            for s in list(regs):
                s.close_soon("shutdown")
        for t in self.tasks:
            t.cancel()
        await asyncio.sleep(0.05)
        await self.db(self.store.close)
        self.dbx.shutdown(wait=True)

    # ------------------------------------------------------------ 工具

    def tier_params(self, tier: str) -> dict:
        return dict(self.cfg["tiers"][tier])

    def bucket(self, machine: str, region: str, tier: str):
        k = (machine, region)
        b = self.buckets.get(k)
        if b is None:
            p = self.tier_params(tier)
            bb = TokenBucket(p["bundle_rate"], p["bundle_cap"])
            yb = TokenBucket(p["byte_rate"], p["byte_cap"]) if p.get("byte_rate") else None
            b = self.buckets[k] = (bb, yb)
        return b

    def broadcast(self, region: str, msg: dict, skip_machine=None, droppable=False):
        for s in list(self.subs.get(region, ())):
            if s.machine != skip_machine:
                s.send(msg, droppable=droppable, region=region)

    def to_machine(self, machine: str, msg: dict):
        for s in list(self.by_machine.get(machine, ())):
            s.send(msg)

    def holder_offline_for(self, machine: str, now: float):
        if self.by_machine.get(machine):
            return None
        return now - self.last_seen.get(machine, self.started)

    # ------------------------------------------------------------ 后台任务

    async def committer(self):
        """组提交（PBV-5-2）。"""
        while True:
            first = await self.put_q.get()
            items = [first]
            deadline = time.monotonic() + self.cfg["group_commit_ms"] / 1000.0
            while len(items) < self.cfg["group_commit_max"]:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                try:
                    items.append(await asyncio.wait_for(self.put_q.get(), left))
                except asyncio.TimeoutError:
                    break
            now = time.time()
            try:
                results = await self.db(self.store.accept_batch, items, now)
            except Exception as e:  # 数据库异常：整批回 nack，客户端稍后重发
                results = [{"status": "nack", "reason": "server_error", "detail": str(e)[:200]}] * len(items)
            for it, r in zip(items, results):
                self.finish_put(it, r, now)

    def finish_put(self, it: dict, r: dict, now: float):
        s: Session = it["sess"]
        cb = it["cb"]
        region = it["region"]
        base = {"id": it["id"], "region": region, "mseq": cb.meta["mseq"]}
        if r["status"] == "dup":
            for b, n in it["taken"]:
                b.refund(n)
            s.send({"t": "bundle.ack", **base, "seq": r["seq"], "h": r["h"], "dup": True, "time": now,
                    "notes": {}, "conflicts": []})
            return
        if r["status"] != "ok":
            for b, n in it["taken"]:
                b.refund(n)
            m = {"t": "bundle.nack", **base, "reason": r["reason"]}
            if "expect" in r:
                m["expect"] = r["expect"]
            s.send(m)
            return
        s.send({"t": "bundle.ack", **base, "seq": r["seq"], "epoch": r["epoch"], "h": r["h"], "time": now,
                "dup": False, "notes": r["notes"], "conflicts": r["conflicts"]})
        who = it.get("who") or {"machine": s.machine, "name": s.name, "pub": s.pub}   # PBS-41-3：代传时推送组员本人的身份
        push = {"t": "push", "region": region, "seq": r["seq"], "epoch": r["epoch"], "h": r["h"],
                "machine": who["machine"], "name": who["name"], "pk": who["pub"], "b": cb.meta_bytes, "sig": cb.sig,
                "steps": cb.steps, "notes": r["notes"], "t_server": now}
        self.fanout(region, push, s, it["patch"])
        if self.on_commit:
            self.on_commit()
        for c in r["conflicts"]:
            notify_pair(self, region, c)
        for cell, holder, lid in r["notes"].get("over_lease", []):
            self.to_machine(holder, {"t": "lease.violated", "region": region, "seq": r["seq"], "by": who["machine"],
                                     "cells": [cell], "lease": lid})
        if r.get("checkpoint"):
            self.broadcast(region, {"t": "checkpoint", **r["checkpoint"]})

    def fanout(self, region: str, push: dict, origin, patch):
        """origin 是发起的连接：同一台设备可能有两条（守护进程和主持的桥接），只跳过发起的那条（PBS-42-4）。"""
        with_patch = None
        for s in list(self.subs.get(region, ())):
            if s is origin:
                continue
            st = s.regions.get(region)
            if st is None:
                continue
            msg = push
            if patch is not None and st["patches"]:
                if with_patch is None:
                    with_patch = dict(push, patch=patch)
                msg = with_patch
            if st["buffer"] is not None:
                st["buffer"].append(msg)
            else:
                s.send(msg, droppable=True, region=region, seq=push["seq"])

    async def sweeper(self):
        while True:
            await asyncio.sleep(self.cfg["lease_sweep"])
            now = time.time()
            rows = await self.db(self.store.lease_expire, now)
            by_region: dict = {}
            for r in rows:
                by_region.setdefault(r["region_id"], []).append(self.store.lease_view(r, now))
            for region, views in by_region.items():
                self.broadcast(region, {"t": "lease.changed", "region": region, "op": "expire", "leases": views})

    async def checkpointer(self):
        while True:
            await asyncio.sleep(60)
            for region in list(self.subs):
                cp = await self.db(self.store.checkpoint_now, region)
                if cp:
                    self.broadcast(region, {"t": "checkpoint", **cp})

    async def maintenance(self):
        import sqlite3
        def owners():
            path=self.store.db.execute("PRAGMA database_list").fetchone()[2]
            return path
        def renew():
            for (org,) in self.store.db.execute("SELECT org FROM policy WHERE plan IS NOT NULL").fetchall():
                member.tier(self.store.db,org,"free")
        while True:
            try:
                await self.db(renew)
                await self.db(chat.purge, self.store)   # PBS-44-1
                await self.db(compute.purge, self.store)   # PBS-54-4
            except (ValueError, sqlite3.Error):
                log.exception("renewal failed")
            path=await self.db(owners)
            if path:
                def run():
                    db=sqlite3.connect(path,isolation_level=None)
                    db.row_factory=sqlite3.Row
                    try:
                        ghapp.refresh_due(db)
                    finally:
                        db.close()
                try:
                    await asyncio.to_thread(run)
                except sqlite3.Error:
                    log.exception("owner refresh failed")
            await asyncio.sleep(3600)

    async def revoker(self):
        while True:
            await asyncio.sleep(5)
            for region, sessions in list(self.subs.items()):
                reg = await self.db(self.store.region,region)
                mode,manual = await self.db(self.store.content_policy,region)
                for s in list(sessions):
                    if region in s.traffic:
                        await self.meter(region,s.traffic.pop(region))
                    state=s.regions.get(region,{})
                    if state.get("tier")!=reg["tier"] or state.get("sync_mode")!=mode or state.get("manual")!=manual or not await self.db(self.store.can_access,s.account,region):
                        s.close_soon("membership or policy changed")
            since = self.revoke_check
            self.revoke_check = time.time()
            rows = await self.db(lambda: self.store.db.execute(
                "SELECT machine_id FROM devices WHERE revoked_at>=?", (since - 1,)).fetchall())
            for r in rows:
                for s in list(self.by_machine.get(r["machine_id"], ())):
                    s.close_soon("revoked")


# ---------------------------------------------------------------- 单个连接


async def handle(ws: WebSocket, hub: Hub):
    if proto.SUBPROTOCOL not in ws.scope.get("subprotocols", []):
        await ws.close(code=1002)
        return
    if site_guard and site_guard.refuse(ws.headers):       # PBS-49
        await ws.close(code=1008)
        return
    await ws.accept(subprotocol=proto.SUBPROTOCOL)
    s = Session(hub, ws)
    sender = asyncio.create_task(s.sender())
    try:
        if await handshake(s):
            if site_guard:
                site_guard.connected(s.machine, ws.headers)
            await serve(s)
    except (WebSocketDisconnect, ConnectionError, asyncio.TimeoutError, asyncio.CancelledError):
        pass
    except Exception:  # 协议错误（坏帧等）：断开这条连接，不影响其他连接
        log.warning("connection error from %s", s.machine, exc_info=True)
        s.close_soon("protocol")
    finally:
        s.closed = True
        if s.img_up:
            image.drop(s.img_up["tmp"])
        if s.th_up:
            image.drop(s.th_up["tmp"])
        for region in list(s.regions):
            if region in s.traffic:
                await hub.meter(region,s.traffic.pop(region))
            hub.subs.get(region, set()).discard(s)
        for region, ms in list(hub.p2p.items()):   # PB-99：掉线即重选
            if ms.get(s.machine) is s:
                del ms[s.machine]
                await p2p_round(hub, region)
        if s.machine:
            hub.by_machine.get(s.machine, set()).discard(s)
            hub.last_seen[s.machine] = time.time()
        s.q.put_nowait(None)
        await asyncio.wait([sender], timeout=1)
        try:
            await ws.close()
        except Exception:
            pass


# ----2026-12-20 22:05 消息里本该是字节串的字段若是大整数，bytes(n) 会分配 n 字节，登记过设备就能拖垮服务 BH-84s
def _bin(x) -> bytes:
    """只认字节串；别的类型一律当坏消息。"""
    if isinstance(x, (bytes, bytearray, memoryview)):
        return bytes(x)
    raise TypeError("bytes expected")
# ----2026-12-20 22:05 消息里本该是字节串的字段若是大整数，bytes(n) 会分配 n 字节，登记过设备就能拖垮服务 BH-84e


async def recv(s: Session, timeout: float) -> dict:
    data = await asyncio.wait_for(s.ws.receive_bytes(), timeout)
    if len(data) > proto.MAX_MESSAGE:
        raise ConnectionError("message too large")
    m=proto.unpack(data)
    key=m.get("region") or next(iter(s.regions),None)
    if isinstance(key,str) and (key in s.regions or m.get("t")=="subscribe") and m.get("t")!="chat.img":   # PBS-44-11：传图不计入流量池
        s.traffic[key]=s.traffic.get(key,0)+len(data)
    return m


async def handshake(s: Session) -> bool:
    hub = s.hub
    m = await recv(s, 30)
    if m["t"] != "hello" or not isinstance(m.get("machine"), str):
        s.close_soon("protocol")
        return False
    v = m.get("v") or [[1, 0], [1, 0]]
    ver = proto.choose_version(v[0], v[1])
    if ver is None:
        s.close_soon("upgrade")
        return False
    nonce = os.urandom(32)
    t0 = time.time()
    s.send({"t": "challenge", "v": list(ver), "nonce": nonce, "time": t0})
    a = await recv(s, 30)
    dev = await hub.db(hub.store.device, m["machine"])
    ok = (a.get("t") == "auth" and dev is not None and dev["revoked_at"] is None
          and time.time() - t0 <= hub.cfg["nonce_ttl"]
          and O.verify(bytes(dev["pubkey"]), _bin(a.get("sig", b"")),
                       nonce + m["machine"].encode() + proto.version_str(ver).encode()
                       + (b"|host|" + hub.server_pk if hub.host_mode else b"")))   # 签名带上主持的公钥：主持不能拿组员的签名去冒充它登录服务器
    if not ok:
        s.close_soon("auth")
        return False
    s.machine, s.account, s.name, s.pub = m["machine"], dev["account_id"], await hub.db(hub.store.shown_name, m["machine"]), bytes(dev["pubkey"])
    hub.by_machine.setdefault(s.machine, set()).add(s)
    s.scope=await hub.db(hub.store.scope,s.machine)
    regions = await hub.db(hub.store.regions_for_account, s.account)
    if s.scope:
        regions=[r for r in regions if r["id"]==s.scope]
    s.send({"t": "welcome", "session": s.sid, "regions": [{"id": r["id"], "tier": r["tier"]} for r in regions],
            "tiers": hub.cfg["tiers"], "time": time.time(), "server_pk": hub.server_pk,
            "lease_ttl": hub.cfg["lease_ttl"], "lease_renew": hub.cfg["lease_renew"], "name": s.name,
            "named": await hub.db(lambda: member.named(hub.store.db, s.account))})   # PBS-55-4
    return True


async def serve(s: Session):
    hub = s.hub
    while not s.closed:
        try:
            m = await recv(s, hub.cfg.get("idle_timeout", 90))
        except asyncio.TimeoutError:
            s.close_soon("idle")
            return
        t = m["t"]
        region=m.get("region")
        if isinstance(region,str) and region in s.regions:
            if not await hub.db(hub.store.can_access,s.account,region):
                s.close_soon("no access")
                return
            until=await hub.meter(region,s.traffic.pop(region,0))
            if until and t in ("bundle.put", "bundle.relay"):   # PBS-41-3：代传也受流量池约束
                try:
                    seq=cbor.loads(_bin(m["b"]))["mseq"]
                except Exception:
                    seq=0
                s.send({"t":"bundle.nack","id":m.get("id"),"region":region,"mseq":seq,
                        "reason":"pool_full","until":until})
                continue
        fn = HANDLERS.get(t)
        if fn is None:
            if "id" in m:
                s.send({"t": "res", "id": m["id"], "ok": False, "error": "unknown_type"})
            continue
        try:
            await fn(s, m)
        except Exception as e:
            if "id" in m:
                s.send({"t": "res", "id": m["id"], "ok": False, "error": f"server_error: {type(e).__name__}"})


def _region_ok(s: Session, m: dict):
    r = m.get("region")
    return r if isinstance(r, str) and r in s.regions else None


async def h_ping(s, m):
    s.send({"t": "pong"})


async def h_subscribe(s: Session, m: dict):
    hub = s.hub
    region = m.get("region")
    rid = m.get("id")
    if not isinstance(region, str) or s.scope not in (None,region) or not await hub.db(hub.store.can_access, s.account, region):
        s.send({"t": "res", "id": rid, "ok": False, "error": "no_access"})
        return
    if (await hub.db(hub.store.self_host, region))["locked"]:   # PB-99-6：组织锁定在仅自主持协作，不和服务器交换数据
        s.send({"t": "res", "id": rid, "ok": False, "error": "self_host_only"})
        return
    reg = await hub.db(hub.store.region, region)
    tier = reg["tier"]
    params = hub.tier_params(tier)
    slot = await hub.db(hub.store.slot_acquire, region, s.machine, params["slots"], time.time())
    extra=m.get("manual")
    if isinstance(extra,list) and len(extra)<=32 and all(isinstance(x,str) and 0<len(x)<=120 and x.count("*")<=4 for x in extra):
        def set_manual():
            db=hub.store.db
            org=reg["org_id"]
            if s.account in member.managers(db,org):
                db.execute("UPDATE policy SET manual=? WHERE org=?",(member.json.dumps(extra),org))
        await hub.db(set_manual)
    mode,manual=await hub.db(hub.store.content_policy,region)
    if m.get("quiet"):   # PBS-42-3：只为发请求，不收推送也不补发
        s.regions[region] = {"sync_mode": mode, "manual": manual, "patches": False, "tier": tier, "buffer": None, "quiet": True}
        mine = [c for c in await hub.db(hub.store.conflicts_list, region, "open") if s.machine in (c["machine_early"], c["assignee"])]
        s.send({"t": "sub_ok", "id": rid, "region": region, "quiet": True, "sync_mode": mode, "manual": manual, "conflicts": mine})
        return
    st = {"sync_mode":mode,"manual":manual,"patches": bool(m.get("patches")) and params["patches"], "tier": tier, "buffer": []}
    s.regions[region] = st
    hub.subs.setdefault(region, set()).add(s)
    since = m.get("since") or [0, 0]
    h = m.get("h") or O.ZERO32
    start_h = None
    if hub.host_mode and isinstance(m.get("have"), dict):   # PBT-7-4
        ok = int(since[1]) > 0 and not (await hub.db(hub.store.subscribe_snapshot, region, int(since[0]), int(since[1]), _bin(h), 1))[1]
        if not ok:
            n, start_h = await hub.db(hub.store.start_for, region, m["have"])
            since, h = [(await hub.db(hub.store.head, region))["epoch"], n], start_h
    hd, reset, start, rows = await hub.db(hub.store.subscribe_snapshot, region, int(since[0]), int(since[1]),
                                          _bin(h), hub.cfg["pull_max"])
    now = time.time()
    leases = await hub.db(hub.store.leases_list, region, now)
    conflicts = await hub.db(hub.store.conflicts_list, region, "open")
    conflicts = [c for c in conflicts if s.machine in (c["machine_early"], c["assignee"])]
    areas = await hub.db(hub.store.areas_list, region)
    chains = await hub.db(hub.store.chains, region)   # PBS-42-2
    s.send({"t": "sub_ok", "chain": chains.get(s.machine, 0), **({"chains": chains} if m.get("chains") else {}), **({"start_h": start_h} if start_h is not None else {}), "id": rid, "region": region, "head": [hd["epoch"], hd["seq"]], "h": hd["h"],
            "content_version":2,"sync_mode":mode,"manual":manual,"reset": reset, "start": start, "slot": slot, "tier": tier, "params": params,
            "leases": leases, "conflicts": conflicts, "areas": areas})
    mine = next((a for a in areas if a["machine"] == s.machine), {"globs": ["**"], "last_change": 0})
    hub.broadcast(region, {"t": "area", "region": region, "machine": s.machine, "join": True, "globs": mine["globs"],
                           "last_change": mine["last_change"]}, skip_machine=s.machine)   # PB-102-4：工作区进了新人
    last = start
    for row in rows:
        if not st["patches"]:
            row = dict(row, patch=None)
        row = {k: v for k, v in row.items() if v is not None}
        s.send({"t": "push", "replay": True, **row})
        last = row["seq"]
    buf, st["buffer"] = st["buffer"], None
    for msg in buf:
        if msg["seq"] > last:
            s.send(msg, droppable=True, region=region, seq=msg["seq"])


async def h_put(s: Session, m: dict, who: dict | None = None):
    """who：主持代传时是被代传设备的身份（PBS-41-3），否则就是本连接。"""
    hub = s.hub
    rid = m.get("id")
    region = m.get("region")
    who = who or {"machine": s.machine, "pub": s.pub, "account": s.account, "name": s.name}
    if region not in s.regions:
        s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": 0, "reason": "not_subscribed"})
        return
    try:
        if not isinstance(m.get("steps", []), list):
            raise TypeError("steps")
        steps = [_bin(x) for x in m.get("steps", [])]
        patch = m.get("patch")
        cb = O.check_bundle(_bin(m["b"]), _bin(m["sig"]), steps, who["pub"],
                            patch=_bin(patch) if patch is not None else None)
        if cb.meta["region"] != region or cb.meta["machine"] != who["machine"]:
            raise O.ObjError("region or machine mismatch")
    except (O.ObjError, KeyError, TypeError) as e:
        await hub.db(hub.store.audit, "bundle.invalid", region, who["machine"], str(e)[:200])
        s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": 0, "reason": "invalid",
                "detail": str(e)[:200]})
        return
    st = s.regions[region]
    params = hub.tier_params(st["tier"])
    mode,manual=await hub.db(hub.store.content_policy,region)
    if not await hub.db(hub.store.can_access,s.account,region):
        s.close_soon("membership changed")
        return
    if mode == "self_host":   # PB-99-6
        s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": cb.meta["mseq"], "reason": "self_host_only"})
        return
    if who["machine"] != s.machine:
        if not await hub.db(hub.store.can_access, who["account"], region):
            s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": cb.meta["mseq"], "reason": "relay_no_access"})
            return
        sl = await hub.db(hub.store.slot_acquire, region, who["machine"], params["slots"], time.time())   # PB-18：并发仍按被代传设备计
        if not sl.get("ok"):
            s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": cb.meta["mseq"], "reason": "no_slot"})
            return
    await hub.db(hub.store.p2p_data, region)   # PB-99-7：有数据进来，撤销「全员关闭」
    if mode!="site" and cb.patch:
        try:
            paths=content.decode(cb.patch)
            if not all(isinstance(k,str) and content.allowed(k,mode,manual) for k in paths):
                cb.patch=None
        except Exception:
            cb.patch=None
    if not params["patches"]:
        cb.patch = None
    bb, yb = hub.bucket(who["machine"], region, st["tier"])
    taken = []
    ok, wait = bb.take(1)
    if ok:
        taken.append((bb, 1))
        if yb is not None:
            n = len(cb.meta_bytes) + sum(len(x) for x in cb.steps) + len(cb.patch or b"")
            ok2, wait2 = yb.take(n)
            if ok2:
                taken.append((yb, n))
            else:
                bb.refund(1)
                taken = []
                ok, wait = False, wait2
    if not ok:
        s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": cb.meta["mseq"], "reason": "rate",
                "retry_after": round(wait, 3)})
        return
    await hub.put_q.put({"region": region, "machine": who["machine"], "cb": cb, "sess": s, "id": rid,
                         "taken": taken, "patch": cb.patch, "who": who,
                         "mute": hub.mute_for(region, who["machine"]),
                         "rebase": bool(m.get("rebase")) or who["machine"] != s.machine or hub.host_mode,
                         "open_chain": hub.host_mode and who["machine"] != s.machine})


async def p2p_round(hub, region: str):
    """PB-99-3：组员变化（加入、离开、开关变化）就开新一轮选举，告诉每台在线设备成员名单和各自开关。"""
    ms = hub.p2p.get(region, {})
    if not ms:
        hub.p2p.pop(region, None)
        return
    term = hub.p2p_term.get(region, 0) + 1
    hub.p2p_term[region] = term
    offs = await hub.db(hub.store.p2p_offs, region, list(ms))
    lock = (await hub.db(hub.store.self_host, region))["locked"]
    mode, manual = await hub.db(hub.store.content_policy, region)
    if hub.p2p_term.get(region) != term:   # 等库的时候又开了新一轮
        return
    hub.p2p_lock[region] = lock
    for peer in ms.values():
        peer.send({"t": "p2p.round", "region": region, "term": term, "members": sorted(ms), "server_off": offs, "locked": lock,
                   "sync_mode": "site" if lock else mode, "manual": manual,
                   "host": hub.p2p_host.get(region) if hub.p2p_host.get(region) in ms else None})   # 现任主持还在就不重选


async def h_relay(s: Session, m: dict):
    """PBS-41-3：主持把组员签过名的批原样代传；按组员本人上传处理。"""
    hub = s.hub
    src = m.get("from")
    dev = await hub.db(hub.store.device, src) if isinstance(src, str) else None
    if dev is None or dev["revoked_at"] is not None or src == s.machine:
        s.send({"t": "bundle.nack", "id": m.get("id"), "region": m.get("region"), "mseq": 0, "reason": "relay_bad_device"})
        return
    await h_put(s, m, {"machine": src, "pub": bytes(dev["pubkey"]), "account": dev["account_id"], "name": await hub.db(hub.store.shown_name, src)})


async def _region_access(s: Session, m: dict):
    region = m.get("region")
    if isinstance(region, str) and s.scope in (None, region) and await s.hub.db(s.hub.store.can_access, s.account, region):
        return region
    s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "no_access"})
    return None


async def h_p2p(s: Session, m: dict):
    """PB-99、PBS-41：开关状态、网络密钥密文。不要求订阅（仅自主持协作的组织不能订阅）。"""
    hub, t = s.hub, m.get("t")
    region = await _region_access(s, m)
    if region is None:
        return
    now = time.monotonic()                        # PBS-46-3：每块板的信令按 60 秒窗口限速
    w = hub.p2p_rate.get(region)
    if w is None or now - w[0] >= 60:
        w = hub.p2p_rate[region] = [now, 0]
    w[1] += 1
    if w[1] > int(hub.cfg.get("p2p_rate", 240)):
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "rate", "retry_after": round(60 - (now - w[0]), 1)})
        return
    try:
        if t == "p2p.state":
            xp, xs = m.get("xpub"), m.get("xsig")
            res = await hub.db(hub.store.p2p_state, region, s.machine, bool(m.get("server_off")), None,
                               bytes(xp) if isinstance(xp, (bytes, bytearray)) else None,
                               bytes(xs) if isinstance(xs, (bytes, bytearray)) else None)
            told = set()
            for peer in list(hub.subs.get(region, ())) + list(hub.p2p.get(region, {}).values()):   # PB-99-4：只告诉同板设备开关状态，不含 IP
                if peer.machine != s.machine and peer not in told:
                    told.add(peer)
                    peer.send({"t": "p2p.peer", "region": region, "machine": s.machine, "name": s.name,
                               "server_off": bool(m.get("server_off"))})
            ms = hub.p2p.setdefault(region, {})
            if m.get("online") is False:
                ms.pop(s.machine, None)
            else:
                ms[s.machine] = s
            await p2p_round(hub, region)
        elif t == "p2p.elect":   # PBT-4-3：服务器只转发承诺和揭示，不参与计算
            ms = hub.p2p.get(region, {})
            v = m.get("v")
            if ms.get(s.machine) is not s or m.get("term") != hub.p2p_term.get(region) or not isinstance(v, (bytes, bytearray)) or len(v) != 32:
                res = {"ok": False, "error": "stale"}
            else:
                for peer in ms.values():
                    peer.send({"t": "p2p.elect", "region": region, "term": m["term"], "phase": m.get("phase"),
                               "machine": s.machine, "v": bytes(v)})
                res = {"ok": True}
        elif t == "p2p.host":   # PBT-7-2：主持公告自己的端口和服务公钥，只转发给本轮成员
            ms, port, spk = hub.p2p.get(region, {}), m.get("port"), m.get("spk")
            if (ms.get(s.machine) is not s or m.get("term") != hub.p2p_term.get(region) or not isinstance(port, int)
                    or not 1 <= port <= 65535 or not isinstance(spk, (bytes, bytearray)) or len(spk) != 32):
                res = {"ok": False, "error": "stale"}
            else:
                hub.p2p_host[region] = s.machine
                for peer in ms.values():
                    if peer is not s:
                        peer.send({"t": "p2p.host", "region": region, "term": m["term"], "machine": s.machine,
                                   "port": port, "spk": bytes(spk)})
                res = {"ok": True}
        elif t == "p2p.reelect":   # PBT-7-3
            now = time.monotonic()
            if (hub.p2p.get(region, {}).get(s.machine) is not s or m.get("term") != hub.p2p_term.get(region)
                    or now - hub.p2p_asked.get(region, -1e9) < 10):
                res = {"ok": False, "error": "stale"}
            else:
                hub.p2p_asked[region] = now
                hub.p2p_host.pop(region, None)
                await p2p_round(hub, region)
                res = {"ok": True}
        elif t == "p2p.key_put":
            res = await hub.db(hub.store.p2p_key_put, region, s.machine, m.get("network"), list(m.get("wraps") or []))
            if res.pop("rekey", False):           # PBS-46-4：换了网络，叫在线设备重新取密钥
                for peer in hub.p2p.get(region, {}).values():
                    if peer is not s:
                        peer.send({"t": "p2p.rekey", "region": region})
        else:
            res = await hub.db(hub.store.p2p_key_get, region, s.machine)
    except StoreError as e:
        res = {"ok": False, "error": str(e)}
    s.send({"t": "res", "id": m.get("id"), **res})


async def h_pull(s: Session, m: dict):
    hub = s.hub
    region = _region_ok(s, m)
    if not region:
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "not_subscribed"})
        return
    limit = max(1, min(int(m.get("limit", hub.cfg["pull_max"])), hub.cfg["pull_max"]))
    rows = await hub.db(hub.store.rows_since, region, int(m.get("since", 0)), limit)
    hd = await hub.db(hub.store.head, region)
    items = []
    # ----2026-12-19 03:20 一次拉 500 批时消息超过 1 MB 上限，连接被断开 PB-87s
    size = 0
    for row in rows:
        if not s.regions[region]["patches"]:
            row = dict(row, patch=None)
        n = sum(len(v) for v in (row.get("patch"), row.get("b"), *(row.get("steps") or [])) if isinstance(v, (bytes, bytearray)))
        if items and size + n > proto.MAX_MESSAGE - 65536:
            break
        size += n
        items.append({k: v for k, v in row.items() if v is not None})
    # ----2026-12-19 03:20 一次拉 500 批时消息超过 1 MB 上限，连接被断开 PB-87e
    s.send({"t": "batch", "id": m.get("id"), "region": region, "items": items, "head": [hd["epoch"], hd["seq"]]})


async def h_lease(s: Session, m: dict):
    hub = s.hub
    region = _region_ok(s, m)
    rid = m.get("id")
    if not region:
        s.send({"t": "res", "id": rid, "ok": False, "error": "not_subscribed"})
        return
    now = time.time()
    t = m["t"]
    st = hub.store
    if t == "lease.acquire":
        items = [x for x in m.get("items", []) if isinstance(x, dict)][: hub.cfg["lease_max"]]
        res = await hub.db(st.lease_acquire, region, s.machine, items, m.get("ttl", hub.cfg["lease_ttl"]), now)
        s.send({"t": "res", "id": rid, "ok": True, "items": res})
        new = [{"id": r["id"], "target": r["target"], "path": r["path"], "mode": r["mode"], "holder": s.machine,
                "expires_in": r["expires_in"]} for r in res if r.get("granted") and r.get("new")]
        if new:
            hub.broadcast(region, {"t": "lease.changed", "region": region, "op": "acquire", "leases": new},
                          skip_machine=s.machine)
    elif t == "lease.renew":
        ok = await hub.db(st.lease_renew, region, s.machine, list(m.get("ids", [])),
                          m.get("ttl", hub.cfg["lease_ttl"]), now)
        s.send({"t": "res", "id": rid, "ok": True, "renewed": ok})
    elif t == "lease.release":
        rows = await hub.db(st.lease_release, region, s.machine, list(m.get("ids", [])))
        s.send({"t": "res", "id": rid, "ok": True, "released": [r["id"] for r in rows]})
        if rows:
            hub.broadcast(region, {"t": "lease.changed", "region": region, "op": "release",
                                   "leases": [st.lease_view(r, now) for r in rows]}, skip_machine=s.machine)
    elif t == "lease.force":
        lid = str(m.get("lease", ""))
        row = await hub.db(lambda: st.db.execute("SELECT holder_machine FROM leases WHERE id=?", (lid,)).fetchone())
        off = hub.holder_offline_for(row["holder_machine"], now) if row else None
        ok, why, r = await hub.db(st.lease_force, region, s.machine, lid, now, off)
        s.send({"t": "res", "id": rid, "ok": ok, "error": None if ok else why})
        if ok:
            hub.broadcast(region, {"t": "lease.changed", "region": region, "op": "force", "by": s.machine,
                                   "leases": [st.lease_view(r, now)]})
    elif t == "lease.list":
        s.send({"t": "res", "id": rid, "ok": True, "leases": await hub.db(st.leases_list, region, now)})


async def h_slot(s: Session, m: dict):
    hub = s.hub
    region = _region_ok(s, m)
    rid = m.get("id")
    if not region:
        s.send({"t": "res", "id": rid, "ok": False, "error": "not_subscribed"})
        return
    now = time.time()
    if m["t"] == "slot.release":
        rows = await hub.db(hub.store.slot_release, region, s.machine)
        s.send({"t": "res", "id": rid, "ok": True})
        if rows:
            hub.broadcast(region, {"t": "lease.changed", "region": region, "op": "release",
                                   "leases": [hub.store.lease_view(r, now) for r in rows]}, skip_machine=s.machine)
    elif m["t"] == "slot.replace":
        target = str(m.get("target", ""))
        ok, why, rows = await hub.db(hub.store.slot_replace, region, s.machine, target, now)
        s.send({"t": "res", "id": rid, "ok": ok, "error": None if ok else why})
        if ok:
            hub.to_machine(target, {"t": "slot.lost", "region": region, "by": s.machine})
            if rows:
                hub.broadcast(region, {"t": "lease.changed", "region": region, "op": "release",
                                       "leases": [hub.store.lease_view(r, now) for r in rows]})
    elif m["t"] == "slot.request":
        reg = await hub.db(hub.store.region, region)
        res = await hub.db(hub.store.slot_acquire, region, s.machine, hub.tier_params(reg["tier"])["slots"], now)
        s.send({"t": "res", "id": rid, **res})


async def h_conflict(s: Session, m: dict):
    hub = s.hub
    region = _region_ok(s, m)
    rid = m.get("id")
    if not region:
        s.send({"t": "res", "id": rid, "ok": False, "error": "not_subscribed"})
        return
    rows = await hub.db(hub.store.conflicts_list,region,m.get("state"))
    s.send({"t":"res", "id":rid, "ok":True, "conflicts":[
        c for c in rows if s.machine in (c["machine_early"],c["assignee"])]})


async def h_git_history(s: Session, m: dict):   # PBS-33
    region = _region_ok(s, m)
    n = await s.hub.db(s.hub.store.git_history, region, s.machine, m) if region else 0
    if "id" in m:
        s.send({"t": "res", "id": m["id"], "ok": bool(region), "n": n})


async def h_git_link(s: Session, m: dict):
    region = _region_ok(s, m)
    if region:
        await s.hub.db(s.hub.store.git_link, region, s.machine, m)
    if "id" in m:
        s.send({"t": "res", "id": m["id"], "ok": bool(region)})


async def h_link_pub(s: Session, m: dict):
    """PB-83-5：已登记的设备不用官网登录，也能给自己的团队登记公开仓。"""
    from pbcore import pubrepo
    from .store import StoreError
    hub, region, rid = s.hub, m.get("region"), m.get("id")
    if (not isinstance(region, str) or s.scope not in (None, region)
            or not await hub.db(hub.store.can_access, s.account, region)):
        s.send({"t": "res", "id": rid, "ok": False, "error": "no_access"})
        return
    try:
        info = await asyncio.to_thread(pubrepo.check, str(m.get("name") or "")[:300])
        org = await hub.db(hub.store._org_of, region)
        out = await hub.db(hub.store.team_link_pub, org, s.account, info)
    except pubrepo.PubRepoError as e:
        s.send({"t": "res", "id": rid, "ok": False, "error": f"public repo: {e}"})
        return
    except StoreError as e:
        s.send({"t": "res", "id": rid, "ok": False, "error": str(e)})
        return
    out.pop("link_state", None)
    s.send({"t": "res", "id": rid, "ok": True, "org": org, **out})


def _globs(v):
    if v is None:
        return None
    if not isinstance(v, list) or not v or len(v) > 32:
        raise ValueError("bad globs")
    out = [x for x in v if isinstance(x, str) and 0 < len(x) <= 256]
    if len(out) != len(v):
        raise ValueError("bad globs")
    return out


async def h_area(s: Session, m: dict):
    """PB-50：声明工作区变化。服务器按冷却判定，并把结果广播给本区域（大屏显示谁在哪个范围）。"""
    hub, rid = s.hub, m.get("id")
    region = _region_ok(s, m)
    if not region:
        s.send({"t": "res", "id": rid, "ok": False, "error": "not_subscribed"})
        return
    try:
        g = _globs(m.get("globs"))
        if g is None:
            raise ValueError
    except ValueError:
        s.send({"t": "res", "id": rid, "ok": False, "error": "bad_globs"})
        return
    online = {k for k, ss in hub.by_machine.items() if any(region in x.regions for x in ss)}
    r = await hub.db(hub.store.area_set, region, s.machine, g, time.time(), hub.cfg["area_cooldown"], online)
    s.send({"t": "res", "id": rid, **r})
    if r["ok"]:
        hub.broadcast(region, {"t": "area", "region": region, **r["area"]}, skip_machine=s.machine)


def notify_pair(hub, region, conflict):
    for k in {conflict["machine_early"], conflict["assignee"]}:
        for peer in [x for x in hub.by_machine.get(k, ()) if region in x.regions]:
            peer.send({"t":"conflict.event", "region":region, "conflict":conflict})


async def h_collab(s, m):
    region = _region_ok(s, m)
    res = (await s.hub.db(s.hub.store.collab, region, s.machine, m)
           if region else {"ok":False,"error":"not_subscribed"})
    s.send({"t":"res","id":m.get("id"),**res})
    if res.get("conflict"):
        notify_pair(s.hub,region,res["conflict"])
    if res.get("agent_message"):
        for peer in list(s.hub.by_machine.get(s.machine, ())):
            if region in peer.regions:
                peer.send({"t":"task.notice","region":region,"text":res["agent_message"]})


def chat_out(hub, region, r) -> dict:
    """发言写库后推给在线的收件设备；返回给发言方的结果。"""
    msg = r.pop("msg", None)
    mine = set(r.pop("mine", []))                 # PBS-46-2：发言人自己的设备，消息带 mine
    for mid in r.pop("dst", []):
        for x in list(hub.by_machine.get(mid, ())):
            if region in x.chat:
                x.send({"t": "chat.msg", "region": region, **msg, **({"mine": True} if mid in mine else {})})
    return r


async def h_chat_post(s, m):
    """PBS-44-11：设备替操作者发言，账号取自连接。"""
    hub, region = s.hub, _region_ok(s, m)
    if not region or hub.host_mode:
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "no_chat"})
        return
    ch = m.get("ch") if isinstance(m.get("ch"), (str, list)) else "area"
    r = chat_out(hub, region, await hub.db(chat.post, hub.store, region, s.account, ch, m.get("text") or "", False, None, m.get("img"), s.machine))
    if "id" in r:
        r["n"] = r.pop("id")                          # id 是协议保留字段
    s.send({"t": "res", "id": m.get("id"), **r})


async def h_chat_img(s, m):
    """PBS-44-11：设备分片传图，一条连接同时只传一张；这部分流量不计入流量池。"""
    hub, region = s.hub, _region_ok(s, m)
    up, data = s.img_up, m.get("data")
    if not region or hub.host_mode or not isinstance(data, (bytes, bytearray)) or len(data) > image.CHUNK:
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "bad_request"})
        return
    if m.get("seq") == 0:
        if up:
            image.drop(up["tmp"])
        b = await hub.db(image.begin, hub.store, region, s.account)
        if not b["ok"]:
            s.img_up = None
            s.send({"t": "res", "id": m.get("id"), **b})
            return
        thumb = m.get("thumb")
        up = s.img_up = {"region": region, "tmp": b["tmp"], "seq": 0, "n": 0, "h": hashlib.sha256(), "task": m.get("for") == "task",   # PBS-56-2
                         "thumb": bytes(thumb) if isinstance(thumb, (bytes, bytearray)) and len(thumb) <= image.MAX_THUMB else None}
    elif not up or up["region"] != region or m.get("seq") != up["seq"]:
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "bad_request"})
        return
    up["n"] += len(data)
    if up["n"] > image.MAX_BYTES:
        image.drop(up["tmp"])
        s.img_up = None
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "too_big", "limit": image.MAX_BYTES})
        return
    up["h"].update(data)
    with open(up["tmp"], "ab") as f:
        f.write(data)
    up["seq"] += 1
    if not m.get("last"):
        s.send({"t": "res", "id": m.get("id"), "ok": True})
        return
    s.img_up = None
    r = await hub.db(image.finish, hub.store, region, s.account, up["tmp"], up["h"].hexdigest(), up["n"], up["thumb"], None, up["task"])
    s.send({"t": "res", "id": m.get("id"), **r})


async def h_task_file(s, m):
    """PBS-56-4：取任务附件，不计入流量池。"""
    region = _region_ok(s, m)
    r = (await s.hub.db(image.task_file, s.hub.store, region, m) if region and not s.hub.host_mode
         else {"ok": False, "error": "no_file" if region else "not_subscribed"})
    s.send({"t": "res", "id": m.get("id"), **r}, meter=False)


async def h_chat(s, m):
    """PBS-44-3、PBS-44-5：设备报告接收选项，补送漏掉的；agent 取走后回执。"""
    hub, region = s.hub, _region_ok(s, m)
    if not region or hub.host_mode:
        s.send({"t": "res", "id": m.get("id"), "ok": False, "error": "no_chat" if region else "not_subscribed"})
        return
    if m["t"] == "chat.got":
        await hub.db(chat.got, hub.store, region, s.machine, m.get("ids"))
        s.send({"t": "res", "id": m.get("id"), "ok": True})
        return
    r = await hub.db(chat.sync, hub.store, region, s.machine, m.get("mode"), m.get("after"), None, m.get("own") is True)
    s.chat.add(region)                            # 查完立刻登记：数据库线程只有一条，之前发的已在补送里，之后发的走推送
    missed = r.pop("missed", [])
    s.send({"t": "res", "id": m.get("id"), **r})
    for x in missed:
        s.send({"t": "chat.msg", "region": region, **x})


async def h_thesis(s, m):
    """PBS-50：学术板。不用先订阅区域，按账号核对权限；只应答，不主动推送。"""
    hub, region, st, op = s.hub, m.get("region"), s.hub.store, m["t"].split(".", 1)[1]

    async def run():
        if (hub.host_mode or not isinstance(region, str) or s.scope not in (None, region)
                or not await hub.db(st.can_access, s.account, region)):
            return {"ok": False, "error": "no_access"}
        if op == "blob":
            return await blob()
        if op == "begin":
            r = await hub.db(thesis.begin, st, region, s.account, m)
            s.th_need = {(region, h): n for h, n in r["need"].items()}
            return r
        if op == "commit":
            return await hub.db(thesis.commit, st, region, s.account, m)
        if op == "list":
            return await hub.db(thesis.listing, st, region, s.account)
        if op == "delete":
            return await hub.db(thesis.delete, st, region, s.account, m.get("board"))
        if op == "read":
            return await hub.db(thesis.read, st, region, m.get("board"), m.get("sha"), m.get("off"))
        return await hub.db(*((thesis.share, st, region, m.get("board"), m.get("on") is True) if op == "share"
                              else (thesis.get, st, region, m.get("board"))))

    async def blob():
        sha, data, up = m.get("sha"), m.get("data"), s.th_up
        size = s.th_need.get((region, sha)) if isinstance(sha, str) else None
        if size is None or not isinstance(data, (bytes, bytearray)) or len(data) > thesis.T.CHUNK:
            return {"ok": False, "error": "bad_request"}
        if m.get("seq") == 0:
            if up:
                image.drop(up["tmp"])
            up = s.th_up = {"k": (region, sha), "tmp": await hub.db(thesis.tmp, st, region), "seq": 0, "n": 0, "h": hashlib.sha256()}
        elif not up or up["k"] != (region, sha) or up["seq"] != m.get("seq"):
            return {"ok": False, "error": "bad_request"}
        up["n"] += len(data)
        up["h"].update(data)
        done = m.get("last") is True
        if up["n"] > size or done and (up["n"] != size or up["h"].hexdigest() != sha):
            image.drop(up["tmp"])
            s.th_up = None
            return {"ok": False, "error": "bad_blob"}
        with open(up["tmp"], "ab") as f:
            f.write(data)
        up["seq"] += 1
        if done:
            s.th_up = None
            s.th_need.pop((region, sha))
            return await hub.db(thesis.keep, st, region, up["tmp"], sha)
        return {"ok": True}

    try:
        r = await run()
    except thesis.Refuse as e:
        r = e.res
    except ValueError as e:
        r = {"ok": False, "error": str(e)}
    s.send({"t": "res", "id": m.get("id"), **r})


async def h_comfy(s, m):
    """PBS-52：ComfyUI 工作流。按账号核对权限；只应答，不主动推送。"""
    hub, region, st, op = s.hub, m.get("region"), s.hub.store, m["t"].split(".", 1)[1]
    try:
        if (hub.host_mode or not isinstance(region, str) or s.scope not in (None, region)
                or not await hub.db(st.can_access, s.account, region)):
            r = {"ok": False, "error": "no_access"}
        elif op == "push":
            r = await hub.db(comfy.push, st, region, s.account, s.pub, m)
        elif op == "list":
            r = await hub.db(comfy.listing, st, region)
        elif op == "delete":
            r = await hub.db(comfy.delete, st, region, s.account, m.get("name"))
        else:
            r = await hub.db(comfy.get if op == "get" else comfy.log, st, region, m.get("name"))
    except comfy.C.ComfyError as e:
        r = e.res
    except ValueError as e:
        r = {"ok": False, "error": str(e)}
    s.send({"t": "res", "id": m.get("id"), **r})


async def h_compute(s, m):
    """PBS-53：算力信箱。只存放和转交签名信封。"""
    hub, region, st, op = s.hub, m.get("region"), s.hub.store, m["t"].split(".", 1)[1]
    try:
        if (hub.host_mode or not isinstance(region, str) or s.scope not in (None, region)
                or not await hub.db(st.can_access, s.account, region)):
            r = {"ok": False, "error": "no_access"}
        elif op == "post":
            r = await hub.db(compute.post, st, region, s.account, s.pub, m)
        elif op == "take":
            r = await hub.db(compute.take, st, region, s.pub, m)
        elif op == "put":
            r = await hub.db(compute.put, st, region, s.pub, m)
        elif op == "files":
            r = await hub.db(compute.files, st, region, s.account)
        elif op == "fetch":
            r = await hub.db(compute.fetch, st, region, s.account, m)
        elif op == "discard":
            r = await hub.db(compute.discard, st, region, s.account, m.get("run"))
        else:
            r = await hub.db(compute.pools, st, region)
    except comfy.C.ComfyError as e:
        r = e.res
    except ValueError as e:
        r = {"ok": False, "error": str(e)}
    s.send({"t": "res", "id": m.get("id"), **r})


class Feeder:
    """主持把服务器来的批和本机存的原始批灌进组内日志（PB-99-13）。对 Hub 来说像一条连接。"""

    def __init__(self, hub: Hub):
        self.hub, self.machine, self.name, self.pub, self.n, self.waiting = hub, "", "", b"", 0, {}

    def send(self, m: dict, **_):
        fut = self.waiting.pop(m.get("id"), None)
        if fut is not None and not fut.done():
            fut.set_result(m)

    async def put(self, region: str, push: dict) -> dict:
        pk, patch = _bin(push["pk"]), push.get("patch")
        cb = O.check_bundle(_bin(push["b"]), _bin(push["sig"]), [_bin(x) for x in push["steps"]], pk,
                            patch=_bin(patch) if patch is not None else None)
        if cb.meta["region"] != region or cb.meta["machine"] != O.machine_id_from_pub(pk):
            raise O.ObjError("region or machine mismatch")
        mid = await self.hub.db(self.hub.store.host_author, region, pk, push.get("name", ""), time.time())
        self.n += 1
        fut = self.waiting[self.n] = asyncio.get_running_loop().create_future()
        await self.hub.put_q.put({"region": region, "machine": mid, "cb": cb, "sess": self, "id": self.n, "taken": [],
                                  "patch": cb.patch, "who": {"machine": mid, "name": push.get("name", ""), "pub": pk},
                                  "rebase": True, "open_chain": True, "mute": self.hub.mute_for(region, mid)})
        return await fut


HANDLERS = {
    "conflict.report":h_collab, "smoke.report":h_collab, "probe.report":h_collab, "smoke.list":h_collab, "task.update":h_collab, "task.file":h_task_file, "conflict.negotiate":h_collab,
    "ping": h_ping, "subscribe": h_subscribe, "bundle.put": h_put, "pull": h_pull,
    "lease.acquire": h_lease, "lease.renew": h_lease, "lease.release": h_lease, "lease.force": h_lease,
    "lease.list": h_lease, "slot.release": h_slot, "slot.replace": h_slot, "slot.request": h_slot,
    "bundle.relay": h_relay, "p2p.state": h_p2p, "p2p.key_put": h_p2p, "p2p.key_get": h_p2p, "p2p.elect": h_p2p, "p2p.host": h_p2p, "p2p.reelect": h_p2p,
    "conflict.list": h_conflict, "git.link": h_git_link, "git.history": h_git_history, "area.set": h_area, "chat.sync": h_chat, "chat.got": h_chat, "chat.post": h_chat_post, "chat.img": h_chat_img, **{f"thesis.{x}": h_thesis for x in ("begin", "blob", "commit", "list", "get", "read", "share", "delete")}, **{f"compute.{x}": h_compute for x in ("post", "take", "pools", "put", "files", "fetch", "discard")}, **{f"comfy.{x}": h_comfy for x in ("push", "list", "get", "log", "delete")}, "team.link_pub": h_link_pub,
}


def create_app(db_path: str, cfg: dict | None = None, key_path: str | None = None, link_token: str | None = None) -> Starlette:
    cfg = proto.server_config(cfg)
    key_path = key_path or os.path.join(os.path.dirname(os.path.abspath(db_path)), "server.key")
    hub = Hub(db_path, cfg, key_path)
    token = linktoken.read_token(link_token)                  # PBS-45：主页与协作板之间的令牌，不配置时只看来源
    webx = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pb-web")
    webst: list = []

    async def ws_endpoint(ws: WebSocket):
        await handle(ws, hub)

    async def healthz(request):
        return PlainTextResponse("ok")

    async def local_board(request):   # PB-68：只给本机主页进程用；经隧道来的请求带 Cloudflare 头，一律拒绝
        h = request.headers
        if (request.client is None or request.client.host not in ("127.0.0.1", "::1")
                or any(k in h for k in ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "cf-visitor"))
                or not linktoken.token_ok(token, h.get("x-pb-link"))):
            return PlainTextResponse("", status_code=404)
        region = request.path_params["region"]
        online = {m for m, ss in hub.by_machine.items() if any(region in getattr(x, "regions", {}) for x in ss)}   # 只算连着这个区域的
        loop = asyncio.get_running_loop()
        # PBS-36：版本号没变就用缓存，不再每次花 250 ms 在数据库线程里重新生成
        vof = lambda m: hashlib.sha256(repr((m, sorted(online))).encode()).hexdigest()[:16]
        ver = vof(await loop.run_in_executor(hub.dbx, hub.store.change_mark, region))
        c = hub.snap_cache.get(region)
        if c and c[0] == ver and time.monotonic() - c[2] < 30:
            snap = c[1]
        else:
            snap = await loop.run_in_executor(hub.dbx, hub.store.board_snapshot, region, online)
            if snap is None:
                return PlainTextResponse("", status_code=404)
            ver = vof(await loop.run_in_executor(hub.dbx, hub.store.change_mark, region))   # 生成快照本身可能写库（流量池结算）
            hub.snap_cache[region] = (ver, snap, time.monotonic())
        if request.query_params.get("since") == ver:
            return PlainTextResponse("", status_code=304, headers={"X-PB-Ver": ver})
        return JSONResponse(dict(snap, t=time.time()), headers={"X-PB-Ver": ver})

    async def local_doc(request):   # PBS-34：同 local_board，只给本机主页进程
        h = request.headers
        if (request.client is None or request.client.host not in ("127.0.0.1", "::1")
                or any(k in h for k in ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "cf-visitor"))
                or not linktoken.token_ok(token, h.get("x-pb-link"))):
            return PlainTextResponse("", status_code=404)
        loop = asyncio.get_running_loop()
        text = await loop.run_in_executor(hub.dbx, hub.store.doc_text, request.path_params["region"], request.query_params.get("path", ""))
        if text is None:
            return PlainTextResponse("", status_code=404)
        return JSONResponse({"text": text})

    def outsider(request):   # PBS-44-2：只给本机主页进程；自定义头让浏览器里的网页没法直接调用
        h = request.headers
        return (request.client is None or request.client.host not in ("127.0.0.1", "::1") or h.get("x-pb-local") != "1"
                or any(k in h for k in ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "cf-visitor", "origin"))
                or not linktoken.token_ok(token, h.get("x-pb-link")))

    async def local_image(request):   # PBS-44-9：聊天图片，传和取；边收边写盘，不整份放内存
        if outsider(request):
            return PlainTextResponse("", status_code=404)
        region = request.path_params["region"]
        if request.method == "GET":
            got = await hub.db(image.path, hub.store, region, request.path_params.get("hash", ""), request.query_params.get("thumb") == "1")
            return FileResponse(got[1], media_type=got[0]) if got else PlainTextResponse("", status_code=404)
        try:
            meta = json.loads(request.headers.get("x-pb-meta") or "")
            account, tn = meta["account"], int(meta.get("thumb") or 0)
            size = int(request.headers.get("content-length") or 0) - tn
            if not isinstance(account, str) or not 0 <= tn <= image.MAX_THUMB:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
        if size > image.MAX_BYTES:
            return JSONResponse({"ok": False, "error": "too_big", "limit": image.MAX_BYTES})
        b = await hub.db(image.begin, hub.store, region, account)
        if not b["ok"]:
            return JSONResponse(b)
        head, n, hs = bytearray(), 0, hashlib.sha256()
        try:
            with open(b["tmp"], "wb") as f:
                async for part in request.stream():
                    if len(head) < tn:
                        k = tn - len(head)
                        head += part[:k]
                        part = part[k:]
                    n += len(part)
                    if n > image.MAX_BYTES:
                        raise ValueError
                    hs.update(part)
                    f.write(part)
        except Exception:
            image.drop(b["tmp"])
            return JSONResponse({"ok": False, "error": "too_big" if n > image.MAX_BYTES else "bad_request"})
        return JSONResponse(await hub.db(image.finish, hub.store, region, account, b["tmp"], hs.hexdigest(), n, bytes(head) or None, None, meta.get("task") is True))

    async def local_thesis(request):   # PBS-50-5：网页和列表，只给本机主页进程
        if outsider(request):
            return PlainTextResponse("", status_code=404)
        q = request.query_params
        if request.path_params["what"] == "list":
            return JSONResponse({"boards": await hub.db(thesis.mine, hub.store, q.get("account") or "")})
        text = await hub.db(thesis.page, hub.store, q.get("nonce"), q.get("share"), q.get("account"), q.get("region"), q.get("board"))
        return PlainTextResponse(text or "", status_code=200 if text else 404)

    async def local_comfy(request):   # PBS-52-4：同上
        if outsider(request):
            return PlainTextResponse("", status_code=404)
        q = request.query_params
        if request.path_params["what"] == "list":
            return JSONResponse({"flows": await hub.db(comfy.mine, hub.store, q.get("account") or "")})
        if request.path_params["what"] == "compute":   # PBS-53-5
            return PlainTextResponse(await hub.db(compute.page, hub.store, q.get("account") or ""))
        if request.path_params["what"] == "file":      # PBS-54-5
            got = await hub.db(compute.locate, hub.store, q.get("region") or "", q.get("account"), q.get("run"), q.get("sha"))
            return FileResponse(got[1], media_type="application/octet-stream", filename=got[0]) if got else PlainTextResponse("", status_code=404)
        text = await hub.db(comfy.page, hub.store, q.get("account"), q.get("region"), q.get("flow"), q.get("v"))
        return PlainTextResponse(text or "", status_code=200 if text else 404)

    async def local_chat(request):
        h = request.headers
        if outsider(request):
            return PlainTextResponse("", status_code=404)
        try:
            if int(h.get("content-length") or 0) > 8192:
                raise ValueError
            b = json.loads(await request.body())
            region, account, ch = request.path_params["region"], b["account"], b["ch"]
            if not isinstance(account, str) or not isinstance(ch, str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
        r = await hub.db(chat.post, hub.store, region, account, ch, b.get("text"), b.get("voice") is True, None, b.get("img"))
        return JSONResponse(chat_out(hub, region, r))

    async def local_act(request):   # PBS-57：大屏新建任务、去休息，只给本机主页进程
        if outsider(request):
            return PlainTextResponse("", status_code=404)
        try:
            if int(request.headers.get("content-length") or 0) > 16384:
                raise ValueError
            b = json.loads(await request.body())
            region, account = request.path_params["region"], b["account"]
            if not isinstance(account, str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
        if request.url.path.endswith("/rest"):
            return JSONResponse(await hub.db(hub.store.rest_set, region, account, b.get("on") is True))
        return JSONResponse(await hub.db(hub.store.task_web, region, account, b))

    # ----2026-12-20 21:30 主页不再直接打开协作板数据库，改走这里 PBS-45s
    def web_run(op, account, arg, name):
        if not webst:
            webst.append(Store(db_path, cfg))
        return admin.web_call(webst[0], op, account, arg, name)

    async def local_web(request):
        if token is None or outsider(request):
            return PlainTextResponse("", status_code=404)
        try:
            if int(request.headers.get("content-length") or 0) > 16384:
                raise ValueError
            b = json.loads(await request.body())
            op, account, arg, name = (b.get(k, "") for k in ("op", "account", "arg", "name"))
            if not all(isinstance(x, str) for x in (op, account, arg, name)) or not op or not account:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return JSONResponse({"error": "bad_request"}, status_code=400)
        out = await asyncio.get_running_loop().run_in_executor(webx, web_run, op, account, arg, name)
        if op == "nick" and "error" not in out:   # PBS-55：改名后，已连着的设备马上用新名字
            for x in [x for v in hub.by_machine.values() for x in v if x.account == account.strip().lower()]:
                x.name = await hub.db(hub.store.shown_name, x.machine)
        for region in list(hub.p2p):              # PBS-46-5：组织切换了「仅自主持协作」，在线的组立刻开新一轮
            if (await hub.db(hub.store.self_host, region))["locked"] != hub.p2p_lock.get(region):
                await p2p_round(hub, region)
        return JSONResponse(out)

    async def local_layout(request):   # PBS-46-1：子模块划分，只给本机主页进程
        if outsider(request):
            return PlainTextResponse("", status_code=404)
        try:
            if int(request.headers.get("content-length") or 0) > 4096:
                raise ValueError
            b = json.loads(await request.body())
            account, key, value = b["account"], b["key"], b["value"]
            if not all(isinstance(x, str) for x in (account, key, value)):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
        return JSONResponse(await hub.db(hub.store.layout_set, request.path_params["region"], account, key, value))
    # ----2026-12-20 21:30 主页不再直接打开协作板数据库，改走这里 PBS-45e

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        await hub.startup()
        yield
        await hub.shutdown()

    if hub.host_mode:   # 组员经隧道进来也显示为本机地址，只靠来源判断的大屏接口不能开
        app = Starlette(routes=[WebSocketRoute("/pbg", ws_endpoint)], lifespan=lifespan)
        app.state.hub = hub
        return app
    app = Starlette(routes=[WebSocketRoute("/pbg", ws_endpoint), Route("/healthz", healthz), Route("/local/board/{region}", local_board), Route("/local/board/{region}/doc", local_doc), Route("/local/board/{region}/chat", local_chat, methods=["POST"]), Route("/local/board/{region}/layout", local_layout, methods=["POST"]),
                            Route("/local/board/{region}/image", local_image, methods=["POST"]), Route("/local/board/{region}/image/{hash}", local_image, methods=["GET"]),
                            Route("/local/board/{region}/task", local_act, methods=["POST"]), Route("/local/board/{region}/rest", local_act, methods=["POST"]),
                            Route("/local/thesis/{what}", local_thesis, methods=["GET"]),
                            Route("/local/comfy/{what}", local_comfy, methods=["GET"]),
                            Route("/local/web", local_web, methods=["POST"])], lifespan=lifespan)
    app.state.hub = hub
    return app
