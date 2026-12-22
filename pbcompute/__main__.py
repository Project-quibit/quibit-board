# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""pbcompute：算力调度 Agent 的命令行（CA-10）。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys

from pb.gitlayer import Git
from pb.localstore import load_config, load_or_create_key, read_json, write_json
from pb.thesis import Fail
from pbcore import comfy as C, objects as O


def key(x) -> str:
    x = x.strip().lower()
    if not C.HASH.fullmatch(x):
        raise SystemExit("应为 64 位十六进制")
    return x


def only_one(home, what):
    """同一目录只能开一个，否则会重复派发。"""
    db = sqlite3.connect(os.path.join(home, what + ".lock"), timeout=0.2, isolation_level=None)
    try:
        db.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        raise SystemExit("这里已经有一个在运行了") from None
    return db


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pbcompute", description="算力调度 Agent（CA）")
    ap.add_argument("--repo", default=".", help="已接入团队的 git 仓库目录")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("id", help="显示本机公钥")
    p = sub.add_parser("agent", help="登记并启动调度端")
    p.add_argument("--label"), p.add_argument("--allow", action="append", default=[], help="允许发起运行的设备公钥")
    p.add_argument("--node", action="append", default=[], metavar="公钥=名字"), p.add_argument("--remove", action="append", default=[], help="从名单里去掉一个公钥")
    p.add_argument("--advisor", nargs=3, metavar=("地址", "模型", "key文件"), help="可选的大模型参谋（CA-8）"), p.add_argument("--no-advisor", action="store_true")
    p.add_argument("--setup", action="store_true", help="只登记，不启动")
    p = sub.add_parser("node", help="登记并启动节点端")
    p.add_argument("--agent", help="调度端公钥"), p.add_argument("--comfy", help="本机 ComfyUI 地址，默认 http://127.0.0.1:8188")
    p.add_argument("--trust", action="append", default=[], help="允许发起运行的设备公钥；写 agent 表示交给调度端把关"), p.add_argument("--untrust", action="append", default=[])
    p.add_argument("--max-secs", type=int, help="单次最长秒数，默认 3600"), p.add_argument("--setup", action="store_true", help="只登记，不启动")
    sub.add_parser("pause", help="本机节点不再接新任务"), sub.add_parser("resume", help="恢复接任务")
    p = sub.add_parser("accept", help="接受某个工作流的风险项")
    p.add_argument("hash")
    p = sub.add_parser("memory", help="调度端的记忆")
    p.add_argument("action", nargs="?", default="show", choices=["show", "export", "import", "forget"]), p.add_argument("arg", nargs="?", default="")
    a = ap.parse_args(argv)

    g = Git(a.repo)
    try:
        pb_dir = g.pb_dir
    finally:
        g.close()
    home = os.path.join(pb_dir, "compute")
    os.makedirs(home, exist_ok=True)
    path = lambda n: os.path.join(home, n + ".json")
    priv, region = load_or_create_key(), load_config(pb_dir).get("region")
    if a.cmd == "id":
        print(O.pub_bytes(priv).hex())
        return 0
    if a.cmd == "agent":
        cfg = read_json(path("agent"), None) or {"label": "算力", "nodes": {}, "requesters": []}
        if a.label:
            cfg["label"] = a.label[:60]
        for x in a.node:
            k, _, name = x.partition("=")
            cfg["nodes"][key(k)] = name[:40] or k[:8]
        cfg["requesters"] = sorted({*cfg["requesters"], *map(key, a.allow)} - set(map(key, a.remove)))
        for k in map(key, a.remove):
            cfg["nodes"].pop(k, None)
        if len(set(cfg["nodes"].values())) != len(cfg["nodes"]):
            raise SystemExit("机器名字不能重复")
        if a.advisor:
            cfg["advisor"] = dict(zip(("url", "model", "key_file"), a.advisor))
        if a.no_advisor:
            cfg.pop("advisor", None)
        write_json(path("agent"), cfg)
        if a.setup:
            print(json.dumps(cfg, ensure_ascii=False, indent=1))
            return 0
        return _serve(pb_dir, home, "agent", priv, region, cfg, path("agent"))
    if a.cmd == "node":
        cfg = read_json(path("node"), None) or {"agent": "", "trust": [], "accepted": [], "comfy": "http://127.0.0.1:8188", "max_secs": 3600, "paused": False}
        if a.agent:
            cfg["agent"] = key(a.agent)
        if a.comfy:
            cfg["comfy"] = a.comfy
        if a.max_secs:
            cfg["max_secs"] = max(a.max_secs, 10)
        if "agent" in a.trust:
            cfg["trust"] = "agent"
        elif a.trust or a.untrust:
            old = cfg["trust"] if isinstance(cfg["trust"], list) else []
            cfg["trust"] = sorted({*old, *map(key, a.trust)} - {x if x == "agent" else key(x) for x in a.untrust})
        if not cfg["agent"]:
            raise SystemExit("第一次要用 --agent 指明调度端公钥")
        write_json(path("node"), cfg)
        if a.setup:
            print(json.dumps(cfg, ensure_ascii=False, indent=1))
            return 0
        return _serve(pb_dir, home, "node", priv, region, cfg, path("node"))
    if a.cmd in ("pause", "resume", "accept"):
        cfg = read_json(path("node"), None)
        if not cfg:
            raise SystemExit("本机还没登记为节点")
        if a.cmd == "accept":
            cfg["accepted"] = sorted({*cfg["accepted"], key(a.hash)})
        else:
            cfg["paused"] = a.cmd == "pause"
        write_json(path("node"), cfg)
        return 0
    return _memory(a, home)


def _memory(a, home) -> int:
    import time
    from .memory import Memory
    mem = Memory(os.path.join(home, "agent.db"))
    try:
        if a.action == "show":
            print(json.dumps(mem.show(time.time()), ensure_ascii=False, indent=1))
        elif a.action == "export":
            write_json(a.arg or "compute-memory.json", mem.export())
        else:
            lock = only_one(home, "agent")      # 改记忆前调度端要先停
            if a.action == "import":
                with open(a.arg, encoding="utf-8") as f:
                    mem.load(json.load(f))
            else:
                mem.forget(key(a.arg))
            lock.close()
    except (OSError, ValueError) as e:
        raise SystemExit(f"记忆文件读写出错：{e}") from None
    finally:
        mem.close()
    return 0


def _serve(pb_dir, home, role, priv, region, cfg, path) -> int:
    from . import link
    if not region:
        raise SystemExit("这个目录还没接入团队：先运行 pb init --pair")
    lock = only_one(home, role)
    if role == "agent":
        from .agent import Agent
        from .memory import Memory
        actor = Agent(priv, region, cfg, Memory(os.path.join(home, "agent.db")))
    else:
        from .comfyapi import Comfy
        from .node import Node
        actor = Node(priv, region, cfg, Comfy(cfg["comfy"]), home)

    def reload():                               # 名单、暂停改了马上生效；读坏了用旧的
        new = read_json(path, None)
        if isinstance(new, dict) and set(cfg) - {"advisor"} <= set(new):
            actor.cfg = new
    try:
        asyncio.run(link.serve(pb_dir, actor, role, reload))
    except KeyboardInterrupt:
        pass
    except Fail as e:
        print(json.dumps(e.res, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
