"""PB-98 / PB-99 实测：本机信令节点 + 协调服务 + 两台设备，选主持、分发密钥、拉起 EasyTier、端口隧道打通。

需要本机已装锁定版本的 easytier-core（pb tunnel install），没装就跳过。
"""
import asyncio
import os
import socket
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from pbcore import objects as O, proto
from pbserver.store import Store
from pb.netclient import Conn
from pb import features, tunnel, p2pkey
from pb.p2pnode import Node

from helpers import Server, TEST_CFG

BIN = tunnel.binary()
SIGNAL = os.environ.get("PB_TEST_SIGNAL")     # 设成 wss://p2p.quibit.work 就走线上信令节点
pytestmark = pytest.mark.skipif(not BIN["ok"], reason="easytier-core 未安装")


def _free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeDaemon:
    def __init__(self, url, priv, pb_dir, region, signal):
        self.priv, self.region = priv, region
        self.machine = O.machine_id_from_pub(O.pub_bytes(priv))
        self.git = SimpleNamespace(pb_dir=pb_dir)
        self.cfg = {"p2p_signal": signal}
        self.notes = []
        self.node = Node(self)
        self.conn = Conn(url, priv, self.on)

    def on(self, m):
        if m.get("t") in ("p2p.round", "p2p.elect"):
            self.node.on_message(m)

    def notice(self, kind, text, **_):
        self.notes.append(text)

    async def join(self):
        await self.conn.connect()
        xp, xs = p2pkey.xpub_signed(self.git.pb_dir, self.priv)
        await self.conn.request({"t": "p2p.state", "region": self.region, "server_off": False, "xpub": xp, "xsig": xs})


def test_two_devices_tunnel(tmp_path):
    srv = Server(tmp_path / "srv")
    st = Store(srv.db, proto.server_config(TEST_CFG))
    st.region_create("r1", "org", "free")
    st.member_add("org", "acc")
    keys = [O.Ed25519PrivateKey.generate() for _ in range(2)]
    for i, k in enumerate(keys):
        st.enroll(O.pub_bytes(k), "acc", "D%d" % i)
    st.close()
    srv.start()
    sp, echo_port = _free(), _free()
    sig = subprocess.Popen([BIN["path"], "--console-log-level", "warn"] + tunnel.signal_args(f"ws://127.0.0.1:{sp}", _free()),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def echo():
        s = socket.socket(); s.bind(("127.0.0.1", echo_port)); s.listen()
        while True:
            c, _ = s.accept(); c.sendall(b"echo:" + c.recv(100)); c.close()
    threading.Thread(target=echo, daemon=True).start()

    dirs = [str(tmp_path / f"d{i}") for i in range(2)]
    for d in dirs:
        features.save(d, {"on": {}, "log": []})
        features.enable(d, "sync", "agent"); features.enable(d, "p2p", "agent")
    devs = [FakeDaemon(srv.url, k, d, "r1", SIGNAL or f"ws://127.0.0.1:{sp}") for k, d in zip(keys, dirs)]
    a, b = devs
    tunnel.expose(a.git.pb_dir, echo_port, confirmed=True)
    local = _free()
    tunnel.open_(b.git.pb_dir, f"{a.machine}:{echo_port}", local)

    async def main():
        for d in devs:
            await d.join()
        end = time.monotonic() + 40
        while time.monotonic() < end and not all(d.node.running for d in devs):
            await asyncio.sleep(0.5)
            for d in devs:   # 后到密钥的设备：下一次刷新时拿到
                if not d.node.running and d.node.result.get("host"):
                    await d.node.apply(d.node.result)
        hosts = {d.node.result.get("host") for d in devs}
        assert len(hosts) == 1 and hosts <= {a.machine, b.machine}
        got = None
        while time.monotonic() < end + 30 and got is None:
            await asyncio.sleep(1)
            try:
                c = socket.create_connection(("127.0.0.1", local), timeout=1); c.settimeout(2)
                c.sendall(b"hi"); r = c.recv(100); c.close()
                got = r if r == b"echo:hi" else None
            except OSError:
                pass
        if got is None:
            for d in devs:
                print("==", d.machine[:8], d.node.running and d.node.running[:2], d.notes)
                print(d.node.running and " ".join(d.node.running[2]))
                print(open(os.path.join(d.git.pb_dir, "tunnel.log"), encoding="utf-8", errors="replace").read()[-1500:])
        assert got == b"echo:hi"
        nets = {tunnel.load(d.git.pb_dir)["ip"] for d in devs}
        assert len(nets) == 2
        for d in devs:
            await d.conn.close()

    try:
        asyncio.run(main())
    finally:
        for d in devs:
            d.node.stop()
        sig.kill()
        srv.stop()
