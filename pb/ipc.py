# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""本机通道客户端（PBD-2）：CLI、MCP、测试用它找守护进程；守护进程不在时自动拉起（PBG-8-1）。"""

from __future__ import annotations

import json
import os
import select
import socket
import subprocess
import sys
import time

from .gitlayer import Git

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ClientDisabled(RuntimeError):
    """PB-108：操作员用 pb off 禁用了整个客户端。"""


class DaemonUnavailable(RuntimeError):
    pass


def pb_dir_of(repo: str) -> str:
    g = Git(repo)
    try:
        return g.pb_dir
    finally:
        g.close()


class Client:
    def __init__(self, repo: str, autostart: bool = True, timeout: float = 5.0):
        self.repo = repo
        self.pb_dir = pb_dir_of(repo)
        self.autostart = autostart
        self.timeout = timeout
        self.sock = None
        self.f = None
        self.token = None
        self.chat = False      # 由 agent 或操作员读返回时才设：顺带取大屏聊天（PBD-36-4）

    def _info(self):
        try:
            with open(os.path.join(self.pb_dir, "daemon.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _try_connect(self) -> bool:
        info = self._info()
        if not info:
            return False
        try:
            s = socket.create_connection(("127.0.0.1", int(info["port"])), timeout=0.5)
        except OSError:
            return False
        s.settimeout(self.timeout)
        self.sock, self.f, self.token = s, s.makefile("rwb"), info["token"]
        return True

    def connect(self):
        if self.sock:
            # 守护进程更新后会重启（PB-104）：旧连接已断就先重连，免得下一次调用白白失败
            if select.select([self.sock], [], [], 0)[0]:
                self.close()
            else:
                return self
        from . import power
        if power.disabled():
            raise ClientDisabled(power.MESSAGE)
        if self._try_connect():
            return self
        if not self.autostart:
            raise DaemonUnavailable("daemon not running")
        spawn_daemon(self.repo)
        deadline = time.time() + 10
        while time.time() < deadline:
            if self._try_connect():
                return self
            time.sleep(0.05)
        raise DaemonUnavailable("daemon did not start")

    def call(self, op: str, _timeout: float | None = None, **args):
        self.connect()
        if _timeout:
            self.sock.settimeout(_timeout)            # 发图要等压缩和上传
        self.f.write((json.dumps({"token": self.token, "op": op, "args": args, **({"chat": True} if self.chat else {})},
                                 ensure_ascii=False) + "\n")
                     .encode("utf-8"))
        self.f.flush()
        try:
            line = self.f.readline()
        finally:
            if _timeout and self.sock:
                self.sock.settimeout(self.timeout)
        if not line:
            raise DaemonUnavailable("daemon closed the connection")
        return json.loads(line)

    def close(self):
        for x in (self.f, self.sock):
            try:
                x and x.close()
            except OSError:
                pass
        self.sock = self.f = None


def spawn_daemon(repo: str, env=None, log_path=None):
    env = dict(env or os.environ)
    env["PYTHONPATH"] = ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    out = open(log_path, "ab") if log_path else subprocess.DEVNULL
    return subprocess.Popen([sys.executable, "-m", "pb", "--repo", repo, "daemon"], cwd=ROOT, env=env,
                            stdin=subprocess.DEVNULL, stdout=out, stderr=out, creationflags=flags,
                            start_new_session=(os.name != "nt"))
