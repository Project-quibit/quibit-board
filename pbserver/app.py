# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""协调服务端：WebSocket 协议、组提交、扇出、租约与空位调度（PBV-1 至 PBV-12）。"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from pbcore import objects as O, proto, content, cbor
from pbcore.ratelimit import TokenBucket

from .store import Store
from . import member, ghapp, pools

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
        self.closed = False

    def send(self, msg: dict, droppable: bool = False, region=None, seq=None) -> bool:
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
        if key in self.regions:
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
        self.last_seen: dict = {}  # machine -> 断开时间
        self.buckets: dict = {}
        self.put_q: asyncio.Queue | None = None
        self.tasks: list = []
        self.started = time.time()
        self.revoke_check = time.time()
        self.snap_cache: dict = {}  # PBS-36：region -> (ver, snap, 生成时间)

    async def db(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.dbx, fn, *args)

    # ------------------------------------------------------------ 生命周期

    async def startup(self):
        self.put_q = asyncio.Queue()
        self.started = time.time()
        await self.db(self.store.restart_grace, self.started)  # PBV-12
        self.tasks = [asyncio.create_task(self.maintenance()),asyncio.create_task(self.committer()), asyncio.create_task(self.sweeper()),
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
        push = {"t": "push", "region": region, "seq": r["seq"], "epoch": r["epoch"], "h": r["h"],
                "machine": s.machine, "name": s.name, "pk": s.pub, "b": cb.meta_bytes, "sig": cb.sig,
                "steps": cb.steps, "notes": r["notes"], "t_server": now}
        self.fanout(region, push, s.machine, it["patch"])
        for c in r["conflicts"]:
            notify_pair(self, region, c)
        for cell, holder, lid in r["notes"].get("over_lease", []):
            self.to_machine(holder, {"t": "lease.violated", "region": region, "seq": r["seq"], "by": s.machine,
                                     "cells": [cell], "lease": lid})
        if r.get("checkpoint"):
            self.broadcast(region, {"t": "checkpoint", **r["checkpoint"]})

    def fanout(self, region: str, push: dict, origin: str, patch):
        with_patch = None
        for s in list(self.subs.get(region, ())):
            if s.machine == origin:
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
                        await self.db(pools.advance,self.store.db,region,s.traffic.pop(region))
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
    await ws.accept(subprotocol=proto.SUBPROTOCOL)
    s = Session(hub, ws)
    sender = asyncio.create_task(s.sender())
    try:
        if await handshake(s):
            await serve(s)
    except (WebSocketDisconnect, ConnectionError, asyncio.TimeoutError, asyncio.CancelledError):
        pass
    except Exception:  # 协议错误（坏帧等）：断开这条连接，不影响其他连接
        log.warning("connection error from %s", s.machine, exc_info=True)
        s.close_soon("protocol")
    finally:
        s.closed = True
        for region in list(s.regions):
            if region in s.traffic:
                await hub.db(pools.advance,hub.store.db,region,s.traffic.pop(region))
            hub.subs.get(region, set()).discard(s)
        if s.machine:
            hub.by_machine.get(s.machine, set()).discard(s)
            hub.last_seen[s.machine] = time.time()
        s.q.put_nowait(None)
        await asyncio.wait([sender], timeout=1)
        try:
            await ws.close()
        except Exception:
            pass


async def recv(s: Session, timeout: float) -> dict:
    data = await asyncio.wait_for(s.ws.receive_bytes(), timeout)
    if len(data) > proto.MAX_MESSAGE:
        raise ConnectionError("message too large")
    m=proto.unpack(data)
    key=m.get("region") or next(iter(s.regions),None)
    if isinstance(key,str) and (key in s.regions or m.get("t")=="subscribe"):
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
          and O.verify(bytes(dev["pubkey"]), bytes(a.get("sig", b"")),
                       nonce + m["machine"].encode() + proto.version_str(ver).encode()))
    if not ok:
        s.close_soon("auth")
        return False
    s.machine, s.account, s.name, s.pub = m["machine"], dev["account_id"], dev["name"], bytes(dev["pubkey"])
    hub.by_machine.setdefault(s.machine, set()).add(s)
    s.scope=await hub.db(hub.store.scope,s.machine)
    regions = await hub.db(hub.store.regions_for_account, s.account)
    if s.scope:
        regions=[r for r in regions if r["id"]==s.scope]
    s.send({"t": "welcome", "session": s.sid, "regions": [{"id": r["id"], "tier": r["tier"]} for r in regions],
            "tiers": hub.cfg["tiers"], "time": time.time(), "server_pk": hub.server_pk,
            "lease_ttl": hub.cfg["lease_ttl"], "lease_renew": hub.cfg["lease_renew"]})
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
            until=await hub.db(pools.advance,hub.store.db,region,s.traffic.pop(region,0))
            if until and t=="bundle.put":
                try:
                    seq=cbor.loads(m["b"])["mseq"]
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
    st = {"sync_mode":mode,"manual":manual,"patches": bool(m.get("patches")) and params["patches"], "tier": tier, "buffer": []}
    s.regions[region] = st
    hub.subs.setdefault(region, set()).add(s)
    since = m.get("since") or [0, 0]
    h = m.get("h") or O.ZERO32
    hd, reset, start, rows = await hub.db(hub.store.subscribe_snapshot, region, int(since[0]), int(since[1]),
                                          bytes(h), hub.cfg["pull_max"])
    now = time.time()
    leases = await hub.db(hub.store.leases_list, region, now)
    conflicts = await hub.db(hub.store.conflicts_list, region, "open")
    conflicts = [c for c in conflicts if s.machine in (c["machine_early"], c["assignee"])]
    areas = await hub.db(hub.store.areas_list, region)
    s.send({"t": "sub_ok", "id": rid, "region": region, "head": [hd["epoch"], hd["seq"]], "h": hd["h"],
            "content_version":2,"sync_mode":mode,"manual":manual,"reset": reset, "start": start, "slot": slot, "tier": tier, "params": params,
            "leases": leases, "conflicts": conflicts, "areas": areas})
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


async def h_put(s: Session, m: dict):
    hub = s.hub
    rid = m.get("id")
    region = m.get("region")
    if region not in s.regions:
        s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": 0, "reason": "not_subscribed"})
        return
    try:
        steps = [bytes(x) for x in m.get("steps", [])]
        patch = m.get("patch")
        cb = O.check_bundle(bytes(m["b"]), bytes(m["sig"]), steps, s.pub,
                            patch=bytes(patch) if patch is not None else None)
        if cb.meta["region"] != region or cb.meta["machine"] != s.machine:
            raise O.ObjError("region or machine mismatch")
    except (O.ObjError, KeyError, TypeError) as e:
        await hub.db(hub.store.audit, "bundle.invalid", region, s.machine, str(e)[:200])
        s.send({"t": "bundle.nack", "id": rid, "region": region, "mseq": 0, "reason": "invalid",
                "detail": str(e)[:200]})
        return
    st = s.regions[region]
    params = hub.tier_params(st["tier"])
    mode,manual=await hub.db(hub.store.content_policy,region)
    if not await hub.db(hub.store.can_access,s.account,region):
        s.close_soon("membership changed")
        return
    if mode!="site" and cb.patch:
        try:
            paths=content.decode(cb.patch)
            if not all(isinstance(k,str) and content.allowed(k,mode,manual) for k in paths):
                cb.patch=None
        except Exception:
            cb.patch=None
    if not params["patches"]:
        cb.patch = None
    bb, yb = hub.bucket(s.machine, region, st["tier"])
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
    await hub.put_q.put({"region": region, "machine": s.machine, "cb": cb, "sess": s, "id": rid,
                         "taken": taken, "patch": cb.patch})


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
    r = await hub.db(hub.store.area_set, region, s.machine, g, time.time(), hub.cfg["area_cooldown"])
    s.send({"t": "res", "id": rid, **r})
    if r["ok"]:
        hub.broadcast(region, {"t": "area", "region": region, **r["area"]}, skip_machine=s.machine)


def notify_pair(hub, region, conflict):
    for peer in list(hub.subs.get(region, ())):
        if peer.machine in (conflict["machine_early"], conflict["assignee"]):
            peer.send({"t":"conflict.event", "region":region, "conflict":conflict})


async def h_collab(s, m):
    region = _region_ok(s, m)
    res = (await s.hub.db(s.hub.store.collab, region, s.machine, m)
           if region else {"ok":False,"error":"not_subscribed"})
    s.send({"t":"res","id":m.get("id"),**res})
    if res.get("conflict"):
        notify_pair(s.hub,region,res["conflict"])
    if res.get("agent_message"):
        for peer in list(s.hub.subs.get(region, ())):
            if peer.machine == s.machine:
                peer.send({"t":"task.notice","region":region,"text":res["agent_message"]})


HANDLERS = {
    "conflict.report":h_collab, "smoke.report":h_collab, "probe.report":h_collab, "smoke.list":h_collab, "task.update":h_collab, "conflict.negotiate":h_collab,
    "ping": h_ping, "subscribe": h_subscribe, "bundle.put": h_put, "pull": h_pull,
    "lease.acquire": h_lease, "lease.renew": h_lease, "lease.release": h_lease, "lease.force": h_lease,
    "lease.list": h_lease, "slot.release": h_slot, "slot.replace": h_slot, "slot.request": h_slot,
    "conflict.list": h_conflict, "git.link": h_git_link, "git.history": h_git_history, "area.set": h_area, "team.link_pub": h_link_pub,
}


def create_app(db_path: str, cfg: dict | None = None, key_path: str | None = None) -> Starlette:
    cfg = proto.server_config(cfg)
    key_path = key_path or os.path.join(os.path.dirname(os.path.abspath(db_path)), "server.key")
    hub = Hub(db_path, cfg, key_path)

    async def ws_endpoint(ws: WebSocket):
        await handle(ws, hub)

    async def healthz(request):
        return PlainTextResponse("ok")

    async def local_board(request):   # PB-68：只给本机主页进程用；经隧道来的请求带 Cloudflare 头，一律拒绝
        h = request.headers
        if (request.client is None or request.client.host not in ("127.0.0.1", "::1")
                or any(k in h for k in ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "cf-visitor"))):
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
                or any(k in h for k in ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "cf-visitor"))):
            return PlainTextResponse("", status_code=404)
        loop = asyncio.get_running_loop()
        text = await loop.run_in_executor(hub.dbx, hub.store.doc_text, request.path_params["region"], request.query_params.get("path", ""))
        if text is None:
            return PlainTextResponse("", status_code=404)
        return JSONResponse({"text": text})

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        await hub.startup()
        yield
        await hub.shutdown()

    app = Starlette(routes=[WebSocketRoute("/pbg", ws_endpoint), Route("/healthz", healthz), Route("/local/board/{region}", local_board), Route("/local/board/{region}/doc", local_doc)], lifespan=lifespan)
    app.state.hub = hub
    return app
