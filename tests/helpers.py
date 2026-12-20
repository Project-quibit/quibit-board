# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""测试辅助：在临时目录里起真实的 uvicorn 服务端子进程。"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TEST_CFG = {
    "group_commit_ms": 5,
    "lease_sweep": 0.2,
    "idle_timeout": 30,
    "tiers": {
        "free": {"window": 0.05, "bundle_rate": 20, "bundle_cap": 20},
        "paid": {"window": 0.02, "bundle_rate": 50, "bundle_cap": 50},
        "tight": {"window": 0.05, "bundle_rate": 0.01, "bundle_cap": 2, "byte_rate": 0, "byte_cap": 0,
                  "patches": False, "slots": 3},
    },
}


def enable_features(pb_dir, names=None):
    """测试里代替操作员确认：开启已实现的高级功能（PB-91）。"""
    from pb import features
    names = names or features.MIGRATED
    features.save(pb_dir, {"on": {n: {"at": 0, "via": "test", "ver": features.REGISTRY[n]["ver"]} for n in names},
                           "log": []})


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Server:
    def __init__(self, workdir, cfg=None, port=None, args=(), env=None):
        self.args, self.env = list(args), dict(env or {})   # PBS-45：令牌文件
        self.dir = str(workdir)
        os.makedirs(self.dir, exist_ok=True)
        self.db = os.path.join(self.dir, "board.db")
        self.cfgpath = os.path.join(self.dir, "server.json")
        with open(self.cfgpath, "w", encoding="utf-8") as f:
            json.dump(cfg or TEST_CFG, f)
        self.port = port or free_port()
        self.url = f"ws://127.0.0.1:{self.port}/pbg"
        self.p = None

    def start(self):
        env = dict(os.environ, PYTHONPATH=ROOT, **self.env)
        self.log = open(os.path.join(self.dir, "server.log"), "ab")
        self.p = subprocess.Popen([sys.executable, "-m", "pbserver", "serve", "--db", self.db, "--port",
                                   str(self.port), "--config", self.cfgpath, *self.args], cwd=ROOT, env=env,
                                  stdout=self.log, stderr=self.log)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=0.5) as r:
                    if r.read() == b"ok":
                        return self
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    def stop(self):
        if self.p and self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()
        self.p = None
        if getattr(self, "log", None):
            self.log.close()
