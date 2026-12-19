# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-99-13 / PBT-7：本机当协作主持时，在守护进程里跑一份协调服务，并和服务器双向搬运原样签名的批。"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import time

from pbcore import objects as O

from .localstore import RecordFile, read_json, write_json
from .netclient import Conn

log = logging.getLogger("pb.hub")

# 组内同步不经过服务器，不需要套餐限流；留上限只防单台设备刷爆主持
TIER = {"window": 0.2, "bundle_rate": 200, "bundle_cap": 500, "byte_rate": 0, "byte_cap": 0, "patches": True, "slots": None}
CFG = {"host_mode": True, "area_cooldown": 0, "tiers": {"free": TIER, "paid": TIER}}
FEED_BATCH = 200


def raw_file(pb_dir: str) -> RecordFile:
    """收到的批原样存一份；本机当上主持时补进组内日志（PBT-7-5）。"""
    os.makedirs(os.path.join(pb_dir, "host"), exist_ok=True)
    return RecordFile(os.path.join(pb_dir, "host", "raw.cborl"))


class HostHub:
    def __init__(self, d):
        self.d = d
        self.region = d.region
        self.dir = os.path.join(d.git.pb_dir, "host")
        os.makedirs(self.dir, exist_ok=True)
        self.state_path = os.path.join(self.dir, "bridge.json")
        self.st = {"port": 0, "epoch": 0, "seq": 0, "h": O.ZERO32.hex(), "up": 0} | (read_json(self.state_path, {}) or {})
        self.hub = self.server = self.task = self.bridge_task = None
        self.ready = asyncio.Event()     # 已经追平服务器，可以让组员连进来
        self.wake_up = asyncio.Event()
        self.up_state = "off"            # 上行状态：off / ok / offline
        self.blocked: dict = {}          # 服务器拒收的设备 -> 原因

    @property
    def spk(self) -> bytes:
        return self.hub.server_pk

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.st['port']}/pbg"

    def save(self):
        write_json(self.state_path, self.st)

    # ---------------------------------------------------------------- 本机协调服务

    async def start(self, devices: list, members: list, mode: str, manual: list):
        import uvicorn
        from pbcore import proto
        from pbserver.app import Feeder, create_app

        if self.hub is None:
            sock = socket.socket()
            try:
                sock.bind(("127.0.0.1", self.st["port"]))
            except OSError:      # 上次的端口被占了：换一个
                sock.close()
                sock = socket.socket()
                sock.bind(("127.0.0.1", 0))
            self.st["port"] = sock.getsockname()[1]
            self.save()
            app = create_app(os.path.join(self.dir, "board.db"), CFG, os.path.join(self.dir, "server.key"))
            self.hub = app.state.hub

            class Quiet(uvicorn.Server):
                def capture_signals(self):      # 不接管守护进程的 Ctrl+C
                    return contextlib.nullcontext()

            await self.hub.db(self.hub.store.host_setup, self.region, devices, mode, manual)
            self.server = Quiet(uvicorn.Config(app, log_config=None, ws="websockets", ws_max_size=proto.MAX_MESSAGE + 65536,
                                               ws_ping_interval=None, lifespan="on", timeout_graceful_shutdown=2))
            self.task = asyncio.create_task(self.server.serve([sock]))
            while not self.server.started:
                if self.task.done():
                    raise RuntimeError("host service did not start")
                await asyncio.sleep(0.02)
            self.feeder = Feeder(self.hub)
            self.hub.on_commit = self.wake_up.set
            await self.feed_raw()
        else:
            await self.hub.db(self.hub.store.host_setup, self.region, devices, mode, manual)
        self.hub.group = set(members)

    async def feed(self, pushes: list):
        """按顺序灌进组内日志；重复的批回 dup，不影响。"""
        for i in range(0, len(pushes), FEED_BATCH):
            rs = await asyncio.gather(*(self.feeder.put(self.region, p) for p in pushes[i:i + FEED_BATCH]), return_exceptions=True)
            for p, r in zip(pushes[i:], rs):
                bad = repr(r) if isinstance(r, BaseException) else r.get("reason") if r["t"] == "bundle.nack" else None
                if bad:
                    log.warning("bundle from %s not taken: %s", p.get("machine"), bad)
                    self.d.notice("host", f"有一批改动没能进入组内日志（来自 {p.get('name') or p.get('machine')}）：{bad}")

    async def feed_raw(self):
        f = raw_file(self.d.git.pb_dir)
        recs = await asyncio.to_thread(f.read_all)
        if recs:
            await self.feed(recs)
            f.rewrite([])                # 已经在 board.db 里了

    async def stop(self):
        if self.bridge_task:
            self.bridge_task.cancel()
            await asyncio.gather(self.bridge_task, return_exceptions=True)
            self.bridge_task = None
        if self.server:
            self.server.should_exit = True       # 走完关闭流程：库要关、线程要停
            try:
                await asyncio.wait_for(self.task, 8)
            except Exception:
                log.exception("host service did not stop cleanly")
        self.hub = self.server = self.task = None

    # ---------------------------------------------------------------- 和服务器的桥接

    def bridge(self, on: bool):
        """on=False：全员关闭或组织锁定，不连服务器。"""
        if on and self.bridge_task is None:
            self.ready.clear()
            self.bridge_task = asyncio.create_task(self.bridge_loop())
        elif not on:
            if self.bridge_task:
                self.bridge_task.cancel()
                self.bridge_task = None
            self.up_state = "off"
            self.ready.set()

    async def bridge_loop(self):
        delay = 1.0
        while True:
            try:
                await self.bridge_once()
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.info("bridge: %s", e)
            self.up_state = "offline"
            self.ready.set()             # 服务器连不上也不能挡住组内协作
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def bridge_once(self):
        buf, news = {}, asyncio.Event()
        box = {"head": 0}

        def on_message(m):
            t = m.get("t")
            if t == "push":
                buf[m["seq"]] = m
                box["head"] = max(box["head"], m["seq"])
            elif t == "gap":
                box["gap"] = True
            elif t == "area" and m.get("machine") not in self.hub.group:
                asyncio.get_running_loop().create_task(self.outside_area(m))
                return
            elif t != "bye":
                return
            news.set()

        conn = Conn(self.d.cfg["server"], self.d.priv, on_message)
        workers = []
        try:
            w = await conn.connect(timeout=5)
            if not self.d.server_key_ok(bytes(w["server_pk"])):
                raise ConnectionError("server key mismatch")
            r = await conn.request({"t": "subscribe", "region": self.region, "content_version": 2, "patches": True, "chains": True,
                                    "since": [self.st["epoch"], self.st["seq"]], "h": bytes.fromhex(self.st["h"])}, timeout=10)
            if r.get("t") != "sub_ok":
                raise ConnectionError(r.get("error", "subscribe failed"))
            if r["reset"]:
                self.st.update(seq=0, h=O.ZERO32.hex())
            self.st["epoch"] = r["head"][0]
            box["head"] = max(box["head"], r["head"][1])
            self.up_state = "ok"
            self.blocked = {}
            for a in r.get("areas", []):
                if a["machine"] not in self.hub.group:
                    await self.outside_area(a)
            workers = [asyncio.create_task(x) for x in (self.down(conn, buf, news, box), self.up(conn, buf, news, box, r),
                                                        conn.closed.wait(), self.pings(conn))]
            done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                t.result()
        finally:
            for t in workers:
                t.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            await conn.close()

    async def pings(self, conn):
        while True:
            await asyncio.sleep(float(self.d.cfg["ping_interval"]))
            await conn.send({"t": "ping"})

    async def outside_area(self, a: dict):
        """没开点对点的协作者直连服务器，它们的工作区也要让组内看到。"""
        if self.hub is None or a.get("globs") in (None, ["**"]):
            return
        r = await self.hub.db(self.hub.store.area_set, self.region, a["machine"], list(a["globs"]), time.time(), 0)
        if r.get("ok"):
            self.hub.broadcast(self.region, {"t": "area", "region": self.region, **r["area"], "join": bool(a.get("join"))})

    async def down(self, conn, buf, news, box):
        """服务器 → 组内。"""
        while True:
            take = []
            while self.st["seq"] + len(take) + 1 in buf:
                take.append(buf.pop(self.st["seq"] + len(take) + 1))
            if take:
                await self.feed([m for m in take if not m.get("mine")])
                self.st.update(seq=self.st["seq"] + len(take), h=bytes(take[-1]["h"]).hex())
                self.save()
                continue
            for k in [k for k in buf if k <= self.st["seq"]]:
                del buf[k]
            if self.st["seq"] >= box["head"] and not box.pop("gap", None):
                self.ready.set()
                news.clear()
                await news.wait()
                continue
            r = await conn.request({"t": "pull", "region": self.region, "since": self.st["seq"], "limit": 500}, timeout=30)
            box["head"] = max(box["head"], r["head"][1])
            for m in r.get("items", []):
                buf.setdefault(m["seq"], m)

    async def up(self, conn, buf, news, box, sub):
        """组内 → 服务器：按组内顺序一批一批代传，服务器已有的跳过。"""
        from pbcore import content
        have, mode, manual = dict(sub.get("chains") or {}), sub.get("sync_mode", "site"), sub.get("manual", [])
        await self.ready.wait()

        async def put(row) -> str:
            me = row["machine"] == self.d.machine
            msg = {"t": "bundle.put" if me else "bundle.relay", "region": self.region, "b": row["b"], "sig": row["sig"],
                   "steps": row["steps"], "rebase": True, **({} if me else {"from": row["machine"]})}
            if row.get("patch") is not None and (mode == "site" or all(content.allowed(p, mode, manual)
                                                                        for p in content.decode(row["patch"]))):
                msg["patch"] = row["patch"]
            while True:
                r = await conn.request(msg, timeout=30)
                if r["t"] == "bundle.ack":
                    if not r.get("dup"):
                        buf[r["seq"]] = {"mine": True, "h": r["h"]}
                        box["head"] = max(box["head"], r["seq"])
                        news.set()
                    return ""
                why = r.get("reason") or r.get("error") or "unknown"
                if why == "rate":
                    await asyncio.sleep(min(30, max(0.2, float(r.get("retry_after", 1)))))
                elif why == "pool_full":
                    await asyncio.sleep(max(1, min(60, r["until"] - time.time())))
                elif why == "server_error":
                    await asyncio.sleep(2)
                elif why == "gap":
                    return f"gap:{r['expect']}"
                else:
                    return why

        while True:
            self.wake_up.clear()
            rows = await self.hub.db(self.hub.store.rows_since, self.region, self.st["up"], 50)
            for row in rows:
                dev, mseq = row["machine"], self.mseq(row)
                if mseq > have.get(dev, 0) and dev not in self.blocked:
                    todo = [row]
                    if mseq > have.get(dev, 0) + 1:      # 服务器缺更早的批
                        todo = [x for x in await self.hub.db(self.hub.store.machine_rows, self.region, dev, have.get(dev, 0) + 1)
                                if self.mseq(x) <= mseq]
                    for x in todo:
                        why = await put(x)
                        if why:
                            self.blocked[dev] = why
                            self.d.notice("host_relay", f"代 {row.get('name') or dev} 上传被服务器拒绝（{why}），组内同步不受影响")
                            break
                        have[dev] = self.mseq(x)
                self.st["up"] = row["seq"]
            if rows:
                self.save()
            else:
                await self.wake_up.wait()

    @staticmethod
    def mseq(row) -> int:
        from pbcore import cbor
        return cbor.loads(bytes(row["b"]))["mseq"]
