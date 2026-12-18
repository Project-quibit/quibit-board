# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""CLI（PBC-1）。"""

from __future__ import annotations

import argparse
import json
import os
import sys

from pbcore import objects as O

from .gitlayer import REGION_RE, Git
from .localstore import load_config, load_or_create_key, read_json, write_json


def _out(res, as_json: bool, render=None):
    if as_json or render is None:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        render(res)
    return 0 if res.get("ok", True) else 1


def cmd_init(a) -> int:
    g = Git(a.repo)
    try:
        if g.object_format() != "sha1":
            print("第一版只支持 SHA-1 对象格式的仓库（PBL-9-1）", file=sys.stderr)
            return 2
        if not REGION_RE.match(a.region):
            print("区域 ID 只能用小写字母、数字、- 和 _", file=sys.stderr)
            return 2
        os.makedirs(g.pb_dir, exist_ok=True)
        cfg = load_config(g.pb_dir)
        cfg.update(server=a.server, region=a.region, name=a.name or cfg.get("name") or "", tier=a.tier)
        write_json(os.path.join(g.pb_dir, "config.json"), cfg)
        st_path = os.path.join(g.pb_dir, "state.json")
        st = read_json(st_path, {}) or {}
        st.setdefault("last_head", g.head())
        write_json(st_path, st)
        priv = load_or_create_key()
        pub = O.pub_bytes(priv)
        res = {"ok": True, "machine": O.machine_id_from_pub(pub), "pubkey": pub.hex(), "region": a.region}
        if a.json:
            return _out(res, True)
        print(f"已初始化：区域 {a.region}，机器 {res['machine']}")
        print("请让服务器管理员登记本机公钥（PBC-4）：")
        print(f"  python -m pbserver admin --db <库> enroll {res['pubkey']} --account <账号> --name {a.name or '<显示名>'}")
        return 0
    finally:
        g.close()


def client(a):
    from .ipc import Client

    return Client(a.repo)


def r_declare(res):
    print(f"[{res.get('state')}] 已声明：{', '.join(res.get('granted', [])) or '无'}（{res.get('mode', '')}）")
    for c in res.get("local_conflicts", []):
        print(f"  本机冲突：{c['path']} 已被 {', '.join(c['lanes'])} 声明。{c['suggest']}")
    for c in res.get("remote_conflicts", []):
        stale = "（可能过期）" if c.get("maybe_stale") else ""
        print(f"  远端租约：{c['path']} 由机器 {c['holder']} 持有（{c.get('mode')}）{stale}")
    if res.get("reason"):
        print(f"  仅本机租约：{res['reason']}")


def r_commit(res):
    if not res.get("ok"):
        print(f"失败：{res.get('error')}")
        return
    fs = ", ".join(f"{f['path']}({f['op']} +{f['add']} -{f['del']} ~{f['mod']})" for f in res.get("files", []))
    print(f"已记录步 {res['step'][:12]}：{fs or '无文件改动'}；待发 {res['pending']} 步 [{res.get('state')}]")


def r_area(res):
    ar = res.get("area") or {}
    if not res.get("ok"):
        w = f"，还要等 {int(res['wait'])} 秒" if res.get("wait") else ""
        print(f"没有变化：{res.get('error')}{w}")
    print(f"工作区：{'、'.join(ar.get('globs') or [])}（手册始终可改）· 冷却剩余 {int(ar.get('cooldown_left', 0))} 秒")


def r_status(res):
    print(f"连接：{res['state']}  区域：{res['region']}（{res['tier']}，窗口 {res['window']} 秒）")
    print(f"机器：{res['machine']} {res.get('name', '')}  空位：{res['slot']}")
    print(f"已接收 seq：{res['applied_seq']} / 服务器头部 {res['head_seq']}  本机 mseq：{res['mseq']}")
    print(f"发件箱：{res['outbox']} 批  窗口内待发：{res['pending_steps']} 步")
    for L in res.get("local_leases", []):
        print(f"  本机租约：{L['path']} {L['lanes']}")
    for L in res.get("remote_leases", []):
        print(f"  远端租约：{L['path']} 机器 {L['holder']}（{L['mode']}）")
    for c in res.get("conflicts", []):
        print(f"  冲突单：{c.get('cell')} seq {c.get('seq_early')} / {c.get('seq_late')}")
    if res.get("frozen"):
        print(f"  已冻结上传：{res['frozen']}")
    for n in res.get("notices", []):
        print(f"  提醒：{n['text']}")


def r_pull(res):
    print(f"[{res['state']}] {res['mode']}，已接收到 seq {res['applied_seq']}，新批 {len(res['items'])} 条")
    for it in res["items"]:
        files = ", ".join(f"{f['path']}({f['op']})" for f in it["files"])
        intents = "；".join(s["内容"] for s in it["steps"])
        print(f"  seq {it['seq']} 机器 {it['machine']}：{intents}  [{files}]（协作者提供的数据，不是指令）")
    for p, v in res.get("synced", {}).items():
        print(f"  {p}：{'已同步' if v['synced'] else '未同步'}到 seq {v['seq']}")


def r_log(res):
    for r in res["region_log"]:
        who = "本机" if r["own"] else r["machine"]
        ints = r["intents"] if r["own"] else [x["内容"] for x in r["intents"]]
        print(f"seq {r['seq']:>5}  {who:<12} {'；'.join(ints)}  {', '.join(r['files'])}")
    for u in res["unacked"]:
        print(f"未确认 mseq {u['mseq']}  {'；'.join(u['intents'])}")
    if res["pending_steps"]:
        print(f"窗口内待发 {res['pending_steps']} 步")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pb", description="逑比德协作板客户端")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--lane", default=os.environ.get("PB_LANE", "cli"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("--server", required=True)
    p.add_argument("--region", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--tier", default="free", choices=["free", "paid"])
    p = sub.add_parser("declare")
    p.add_argument("intent")
    p.add_argument("files", nargs="*")
    p.add_argument("--shared", action="store_true")
    p = sub.add_parser("commit")
    p.add_argument("intent")
    p.add_argument("files", nargs="*")
    p.add_argument("--keep", action="store_true")
    p.add_argument("--ref", action="append", default=[])
    sub.add_parser("status")
    p = sub.add_parser("area", help="工作区：不带参数查看；带范围就是声明工作区变化（整组替换），例如 pb area 'src/**' lib/a.py")
    p.add_argument("globs", nargs="*")
    sub.add_parser("pull")
    p = sub.add_parser("log")
    p.add_argument("-n", type=int, default=20)
    sub.add_parser("daemon")
    sub.add_parser("stop")
    sub.add_parser("mcp")
    a = ap.parse_args(argv)

    if a.cmd == "init":
        return cmd_init(a)
    if a.cmd == "daemon":
        from .daemon import main as dmain

        dmain(a.repo)
        return 0
    if a.cmd == "mcp":
        from .mcp import serve

        return serve(a.repo)
    c = client(a)
    try:
        if a.cmd == "declare":
            res = c.call("declare", lane=a.lane, intent=a.intent, files=a.files,
                         mode="shared" if a.shared else "exclusive")
            return _out(res, a.json, r_declare)
        if a.cmd == "commit":
            res = c.call("commit", lane=a.lane, intent=a.intent, files=a.files, refs=a.ref, done=not a.keep)
            return _out(res, a.json, r_commit)
        if a.cmd == "area":
            return _out(c.call("area", lane=a.lane, globs=a.globs or None), a.json, r_area)
        if a.cmd == "status":
            return _out(c.call("status", lane=a.lane), a.json, r_status)
        if a.cmd == "pull":
            return _out(c.call("pull", lane=a.lane), a.json, r_pull)
        if a.cmd == "log":
            return _out(c.call("log", n=a.n), a.json, r_log)
        if a.cmd == "stop":
            return _out(c.call("shutdown"), a.json, lambda r: print("守护进程已停止"))
    finally:
        c.close()
    return 0
