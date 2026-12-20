# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-99 / PBT：守护进程里的互联节点。

收到 p2p.round（成员名单变了）→ 先承诺后揭示选主持 → 取网络密钥（没有就生成并分发）→ 按角色拉起 easytier-core。
主持：need-p2p，组员都和它打洞；组员：disable-p2p，组员之间经主持中转（2.6.4 本机实测，PB-99-10）。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import subprocess
import time

from . import host, p2pkey, tunnel

log = logging.getLogger("pb.p2p")
PHASE_WAIT = 8.0          # 每个阶段最多等这么久，没到的出局
SOLO_GRACE = 6.0          # 只剩自己时先等这么久再拆（信令闪断）
HOST_WAIT = 60.0          # 等主持公告的时间
CATCH_UP = 60.0           # 主持先追平服务器再开门，最多等这么久
HOST_PORT = 45110         # 主持通道端口（PBT-4-1），在白名单内


class Node:
    def __init__(self, d):
        self.d = d                      # 守护进程
        self.term = 0
        self.members: list = []
        self.offs: dict = {}
        self.locked = False
        self.rnd = b""
        self.commits: dict = {}
        self.reveals: dict = {}
        self.task = None
        self.proc = None
        self.running: tuple | None = None   # (network, role, ip, 参数摘要)
        self.result: dict = {}
        self.round: dict = {}
        self.hub = None                 # 本机当主持时的协调服务（pb/hub.py）
        self.route: dict | None = None  # 星型同步的数据连接该连哪里：{"src", "url", "spk"}
        self.hosts: dict = {}           # 主持设备 -> 它的公告（PBT-7-2）
        self.told = asyncio.Event()
        self.hub_lock = asyncio.Lock()

    @property
    def sig(self):
        """信令连接（PBT-7-1）。"""
        return getattr(self.d, "sig", None) or self.d.conn

    def set_route(self, route):
        if route != self.route:
            self.route = route
            if hasattr(self.d, "route_ev"):
                self.d.route_ev.set()

    # ---------------------------------------------------------------- 消息

    def on_message(self, m: dict):
        if m["t"] == "p2p.round":
            if self.task:
                self.task.cancel()
            self.round = m
            self.term, self.members, self.offs, self.locked = m["term"], list(m["members"]), dict(m["server_off"]), bool(m["locked"])
            self.commits, self.reveals = {}, {}
            self.task = asyncio.get_running_loop().create_task(self.elect_round(self.term))
        elif m["t"] == "p2p.host":
            self.hosts[m["machine"]] = {"port": m["port"], "spk": bytes(m["spk"])}
            self.told.set()
        elif m["t"] == "p2p.rekey":                   # PBT-8-3：有人换了网络密钥，按当前角色重新取钥重连
            if self.result.get("host"):
                asyncio.get_running_loop().create_task(self._reapply())
        elif m.get("term") == self.term:
            box = self.commits if m.get("phase") == "commit" else self.reveals
            box[m["machine"]] = bytes(m["v"])

    async def _send(self, phase: str, v: bytes):
        await self.sig.request({"t": "p2p.elect", "region": self.d.region, "term": self.term, "phase": phase, "v": v}, timeout=5)

    async def _wait(self, box: dict, want: set):
        end = time.monotonic() + PHASE_WAIT
        while not want <= set(box) and time.monotonic() < end:
            await asyncio.sleep(0.1)

    async def elect_round(self, term: int):
        try:
            if self.d.machine not in self.members:
                return
            if len(self.members) < 2:        # 只剩自己：没人可协作。信令抖动时先等等，别急着拆
                if self.route or self.running:
                    await asyncio.sleep(SOLO_GRACE)
                self.result = {}
                return await self.leave()
            cur = self.round.get("host")
            if cur and not host.need_reelect(cur, self.offs, self.locked, self.members):   # 现任主持还在：不重选
                res = {"host": cur, "pool": [], "out": [],
                       "all_off": self.locked or all(self.offs.get(x) for x in self.members)}
            else:
                self.hosts.pop(cur, None)
                self.rnd, h = host.new_round()
                await self._send("commit", h)
                await self._wait(self.commits, set(self.members))
                await self._send("reveal", self.rnd)
                await self._wait(self.reveals, set(self.commits))
                if term != self.term:
                    return
                res = host.elect(term, self.commits, self.reveals, self.offs, self.locked)
            self.result = res
            st = tunnel.load(self.d.git.pb_dir)
            st["host"], st["term"] = res["host"], term
            tunnel.save(self.d.git.pb_dir, st)
            if res["host"] is None:
                return await self.leave()
            await self.apply(res)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("p2p round failed")

    async def leave(self):
        self.set_route(None)
        await self.drop_hub()
        self.stop()

    # 新一轮来了会取消上一轮。起停主持服务不能停在半路（端口占着、库开着），所以用 shield 让它做完，下一轮排队等
    async def drop_hub(self):
        async def stop():
            async with self.hub_lock:
                if self.hub is not None:
                    h, self.hub = self.hub, None
                    await h.stop()
        await asyncio.shield(stop())

    async def start_hub(self, *a):
        async def start():
            from .hub import HostHub
            async with self.hub_lock:
                if self.hub is None:
                    self.set_route(None)
                    self.hub = HostHub(self.d)
                try:
                    await self.hub.start(*a)
                except Exception:
                    h, self.hub = self.hub, None
                    await h.stop()
                    raise
        await asyncio.shield(start())

    async def reelect(self):
        """PBT-7-3：连不上主持，请服务器再开一轮。"""
        self.hosts.pop(self.result.get("host"), None)
        self.set_route(None)
        try:
            await self.sig.request({"t": "p2p.reelect", "region": self.d.region, "term": self.term}, timeout=5)
        except Exception:
            pass

    # ---------------------------------------------------------------- 密钥（PBT-2-1）

    async def _reapply(self):
        try:
            await self.apply(self.result)
        except Exception:
            log.exception("p2p rekey failed")

    async def rotate(self) -> dict:
        """PBT-8-1：本机生成新网络密钥，给板上每台签名核对通过的设备各加密一份。"""
        r = await self.sig.request({"t": "p2p.key_get", "region": self.d.region}, timeout=5)
        if not r.get("ok", True):
            return {"ok": False, "error": r.get("error") or "key_get_failed"}
        net = p2pkey.new_network()
        devs = [dict(x, pub=bytes(x["pub"]), xpub=bytes(x["xpub"]) if x.get("xpub") else None,
                     xsig=bytes(x["xsig"]) if x.get("xsig") else None) for x in r.get("devices", [])]
        wr = p2pkey.wraps_for(net, devs)
        if not any(w["dev"] == self.d.machine for w in wr):
            return {"ok": False, "error": "no_own_key", "message": "本机还没向服务器报告点对点公钥，先开启 p2p 并上线一次。"}
        res = await self.sig.request({"t": "p2p.key_put", "region": self.d.region, "network": net["network"], "wraps": wr}, timeout=5)
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error") or "key_put_failed"}
        if self.result.get("host"):
            asyncio.get_running_loop().create_task(self._reapply())
        return {"ok": True, "devices": len(wr), "skipped": len(devs) - len(wr)}

    async def devices(self) -> list:
        r = await self.sig.request({"t": "p2p.key_get", "region": self.d.region}, timeout=5)
        return [dict(x, pub=bytes(x["pub"])) for x in r.get("devices", [])]

    async def network(self, create: bool = True) -> dict | None:
        pb_dir = self.d.git.pb_dir
        r = await self.sig.request({"t": "p2p.key_get", "region": self.d.region}, timeout=5)
        net = None
        if r.get("ct"):
            try:
                net = p2pkey.unwrap(pb_dir, bytes(r["ct"]))
            except Exception:
                net = None
        if net is None and not r.get("any") and create:   # 只由主持生成，免得两台同时各生成一把
            net = p2pkey.new_network()
        if net is None:
            return None              # 等组内有密钥的设备给本机加密一份
        devs = [dict(x, pub=bytes(x["pub"]), xpub=bytes(x["xpub"]) if x.get("xpub") else None,
                     xsig=bytes(x["xsig"]) if x.get("xsig") else None) for x in r.get("devices", [])]
        have = set(r.get("have") or []) if r.get("network") == net["network"] else set()
        if create and have - {x["machine"] for x in devs}:   # PBT-8-2：持有当前密钥的设备有的已不在板上，主持换一把
            net, have = p2pkey.new_network(), set()
            self.d.notice("p2p", "有设备离开了协作板，已自动更换点对点网络密钥")
        missing = [x for x in devs if x["machine"] not in have]
        if missing:
            wr = p2pkey.wraps_for(net, missing)
            if wr:
                await self.sig.request({"t": "p2p.key_put", "region": self.d.region, "network": net["network"], "wraps": wr}, timeout=5)
        return net

    # ---------------------------------------------------------------- 进程（PBT-1-2）

    async def apply(self, res: dict):
        b = tunnel.binary()
        loop_only = bool(self.d.cfg.get("p2p_loopback"))      # 只给测试用：都在本机时不起 EasyTier，直接连主持的端口
        if not b["ok"] and not loop_only:
            self.d.notice("p2p", b.get("message") or "点对点组件不可用：" + b["error"])
            return
        star = hasattr(self.d, "route_ev")                    # 守护进程才做星型同步；单测里的替身只起隧道
        me, hub_port, fwd = res["host"] == self.d.machine, HOST_PORT, None
        if me and star:
            mode = "site" if self.locked else self.round.get("sync_mode") or "site"
            await self.start_hub(await self.devices(), list(self.members), mode, self.round.get("manual") or [])
            self.hub.bridge(not res["all_off"])
            hub_port = self.hub.st["port"]
        elif star:
            await self.drop_hub()
            end = time.monotonic() + HOST_WAIT
            while res["host"] not in self.hosts:              # 等主持起好并公告
                self.told.clear()
                try:
                    await asyncio.wait_for(self.told.wait(), max(0.1, end - time.monotonic()))
                except asyncio.TimeoutError:
                    return await self.reelect()
            hub_port = self.hosts[res["host"]]["port"]
            fwd = hub_port if loop_only else self._fwd_port()
        if not loop_only and not await self.tunnel(b, res, me, hub_port, fwd):
            return
        if not star:
            return
        if me:
            try:
                await asyncio.wait_for(self.hub.ready.wait(), CATCH_UP)
            except asyncio.TimeoutError:
                pass                                          # 历史太长：边追边服务
            self.set_route({"src": "h:" + self.d.machine, "url": self.hub.url, "spk": self.hub.spk})
            await self.sig.request({"t": "p2p.host", "region": self.d.region, "term": self.term, "port": hub_port,
                                    "spk": self.hub.spk}, timeout=5)
        else:
            self.set_route({"src": "h:" + res["host"], "url": f"ws://127.0.0.1:{fwd}/pbg", "spk": self.hosts[res["host"]]["spk"]})

    def _fwd_port(self) -> int:
        st = tunnel.load(self.d.git.pb_dir)
        if not st.get("fwd"):
            st["fwd"] = tunnel._free_port()
            tunnel.save(self.d.git.pb_dir, st)
        return st["fwd"]

    async def tunnel(self, b: dict, res: dict, me: bool, hub_port: int, fwd: int | None) -> bool:
        net = await self.network(me)
        for _ in range(15):                # 密钥由组里已有的设备分发，刚加入时要等一下
            if net is not None:
                break
            await asyncio.sleep(2)
            net = await self.network(me)
        if net is None:
            self.d.notice("p2p", "还没拿到互联网络密钥，等协作者上线后自动分发")
            return False
        role = "host" if me else "member"
        taken, ips = set(), {}
        for dev in sorted(self.members):
            ips[dev] = tunnel.vip(dev, taken)
            taken.add(ips[dev])
        st = tunnel.load(self.d.git.pb_dir)
        rpc = st.get("rpc") if st.get("rpc_net") == net["network"] else None
        rpc = rpc or tunnel._free_port()   # 只听本机；同一台机器上可能有多个板
        alias = "d" + hashlib.sha256((net["network"] + self.d.machine).encode()).hexdigest()[:8]   # 对端看到的名字不含主机名
        a = tunnel.args(net["network"], alias, ips[self.d.machine], role, st, ips, hub_port if me else HOST_PORT, rpc,
                        signal_url=self.d.cfg.get("p2p_signal") or tunnel.SIGNAL_URL)
        if fwd:
            a += ["--port-forward", f"tcp://127.0.0.1:{fwd}/{ips[res['host']]}:{hub_port}"]
        key = (net["network"], role, tuple(a))
        if self.running == key and self.proc and self.proc.poll() is None:
            return True
        self.stop()
        logf = open(os.path.join(self.d.git.pb_dir, "tunnel.log"), "ab")
        env = dict(os.environ, ET_NETWORK_SECRET=net["secret"])
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen([b["path"], "--console-log-level", "warn"] + a, stdout=logf, stderr=subprocess.STDOUT,
                                     env=env, creationflags=flags)
        self.running = key
        st.update(host=res["host"], role=role, ip=ips[self.d.machine], peers_ip=ips, rpc=rpc, rpc_net=net["network"], pid=self.proc.pid)
        tunnel.save(self.d.git.pb_dir, st)
        self.d.notice("p2p", "已加入点对点协作" + ("，本机是协作主持者" if me else ""))
        return True

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc, self.running = None, None
