# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-99-13 实测：两台真守护进程经真 EasyTier 隧道做星型同步。没装 easytier-core 就跳过。"""
import os
import shutil
import subprocess
import time

import pytest

from pb import tunnel

from test_p2p_live import BIN, SIGNAL, _free
from test_star import begin, finish, make, server_files, star
from test_sync_modes import edit, read, until

pytestmark = pytest.mark.skipif(not BIN["ok"], reason="easytier-core 未安装")


def test_star_over_tunnel(tmp_path):
    sp = _free()
    sig = subprocess.Popen([BIN["path"], "--console-log-level", "warn"] + tunnel.signal_args(f"ws://127.0.0.1:{sp}", _free()),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    srv, ms = make(tmp_path, ["a", "b"], p2p=("a", "b"), extra={"p2p_signal": SIGNAL or f"ws://127.0.0.1:{sp}", "area_cooldown": 0})
    a, b = ms
    pids = []
    try:
        for m in ms:     # 测试里每台设备有自己的 PB_HOME
            shutil.copytree(tunnel.bin_dir(), tunnel.bin_dir(m.home))
        tunnel.save(b.pb, dict(tunnel.load(b.pb), server_off=True))      # b 只经主持同步，走不到服务器
        begin(ms)
        t = time.time()
        assert star(ms, 90) is a
        print("星型接通用时", round(time.time() - t, 1), "秒")
        pids = [tunnel.load(m.pb)["pid"] for m in ms]
        st = tunnel.load(b.pb)
        assert st["role"] == "member" and st["fwd"]
        t = time.time()
        edit(b, "src/b.txt", "from b\n")
        until(lambda: read(a, "src/b.txt") == "from b\n", what="b to a")
        t1 = time.time()
        edit(a, "src/a.txt", "from a\n")
        until(lambda: read(b, "src/a.txt") == "from a\n", what="a to b")
        print("b→a", round(t1 - t, 2), "秒；a→b", round(time.time() - t1, 2), "秒")
        until(lambda: {(a.mid, "src/a.txt"), (b.mid, "src/b.txt")} <= server_files(srv), what="server")
    finally:
        finish(srv, ms)
        sig.kill()
    # 守护进程退出后隧道进程也要退出
    for p in pids:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {p}"], capture_output=True).stdout if os.name == "nt" else b""
        assert str(p).encode() not in out
