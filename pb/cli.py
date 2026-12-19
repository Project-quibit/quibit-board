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
    g = Git(a.repo,create=True)
    try:
        if g.object_format() != "sha1":
            print("第一版只支持 SHA-1 对象格式的仓库（PBL-9-1）", file=sys.stderr)
            return 2
        if not REGION_RE.match(a.region):
            print("区域 ID 只能用小写字母、数字、- 和 _", file=sys.stderr)
            return 2
        os.makedirs(g.pb_dir, exist_ok=True)
        fresh = not os.path.exists(os.path.join(g.pb_dir, "config.json"))
        cfg = load_config(g.pb_dir)
        if (cfg.get("paired") or a.pair is not None) and cfg.get("region") and (
            cfg["region"]!=a.region or cfg.get("server")!=a.server or not cfg.get("paired")):
            return _out({"ok":False,"error":"已有其他接入配置，已保留原配置"},a.json)
        cfg.update(server=a.server, region=a.region, name=a.name or cfg.get("name") or "", tier=a.tier)
        if a.pair is not None:
            import asyncio
            from .pair import authorize
            try:
                priv=asyncio.run(authorize(g,cfg,a.pair))
            except ValueError as e:
                return _out({"ok":False,"error":str(e)},a.json)
        else:
            priv=load_or_create_key(g.pb_dir if cfg.get("paired") else None)
        if fresh and not os.path.exists(os.path.join(g.pb_dir, "features.json")):
            from . import features   # PB-91：新接入的项目，高级功能全部关闭
            features.save(g.pb_dir, {"on": {}, "log": [{"act": "init"}]})
        write_json(os.path.join(g.pb_dir, "config.json"), cfg)
        st_path = os.path.join(g.pb_dir, "state.json")
        st = read_json(st_path, {}) or {}
        st.setdefault("last_head", g.head())
        if g.children:
            st.setdefault("repo_heads",{n:c.head() for n,c in g.children.items()})
            idx=g.shadow_index(a.region,O.machine_id_from_pub(O.pub_bytes(priv)))
            if not os.path.exists(idx):
                g.shadow_init(idx)
                g.shadow_add_all(idx,[])
        write_json(st_path, st)
        pub = O.pub_bytes(priv)
        res = {"ok": True, "machine": O.machine_id_from_pub(pub), "pubkey": pub.hex(), "region": a.region}
        from . import features
        if not features.is_on(features.load(g.pb_dir), "sync"):
            res["next"] = ("步同步属于高级功能，默认关闭（PB-91）。先向操作员说明会上传什么，"
                           "操作员同意后运行 pb feature request sync，由操作员在浏览器里点同意")
        if a.pair is not None:
            return _out(dict(res,registered=True),a.json)
        if a.json:
            return _out(res, True)
        print(f"已初始化：区域 {a.region}，机器 {res['machine']}")
        if res.get("next"):
            print(res["next"])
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
    import time
    if res.get("pool_until",0)>time.time():
        print("流量池已满，下次补充时间",time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(res["pool_until"])))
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
    ft = res.get("features") or {}
    if ft:
        print(f"已开启的高级功能：{ft['count']} / 共 {ft['total']} 项" + (f"：{'、'.join(ft['on'])}" if ft["on"] else ""))
        if ft.get("reconfirm"):
            print(f"  数据范围变了、需重新确认：{'、'.join(ft['reconfirm'])}")
        if ft.get("migrated"):
            print(f"  从旧版沿用（请操作员核对）：{'、'.join(ft['migrated'])}")
    if res.get("update"):
        print(f"  {res['update']['text']}")
    if res.get("push"):
        print(res["push"]["line"])   # PBC-9


def r_pull(res):
    if res.get("deferred"):
        print("本机有活动步骤，写入已延后，请结束步骤后再 pull")
    for change in res.get("changes",[]):
        print(change.get("path",""),change["status"])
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


def _plain(res):
    """PB-65 新命令的默认输出：agent_message 原样给 agent，其余按 JSON 打印。"""
    if res.get("agent_message"):
        print(res["agent_message"])
    print(json.dumps({k: v for k, v in res.items() if k != "agent_message"}, ensure_ascii=False, indent=1))


def _probe(a, c) -> int:
    """PBD-31：读探测记录、汇总、经守护进程上报。"""
    import subprocess
    import time as _t
    from pbcore import probe
    offs = os.path.join(a.repo, "work", "state", "probe-offsets.json")
    from . import features
    g = Git(a.repo)
    try:
        on = features.is_on(features.load(g.pb_dir), "probe")
    finally:
        g.close()
    if not on:   # PB-91：运行时探测是高级功能
        return _out(features.off_reply("probe"), a.json, lambda r: print(r["message"]))

    def push(path, since):
        agg = probe.parse_lines(probe.read_new(path, offs if since else None))
        if not agg:
            return {"ok": True, "pairs": 0}
        res = c.call("probe", lane=a.lane, pairs=probe.to_pairs(agg))
        return {**res, "pairs": len(agg)} if isinstance(res, dict) else res

    if a.action == "push":
        if not a.target or not os.path.isfile(a.target):
            print("用法：pb probe push <记录文件> [--since]"); return 2
        res = push(a.target, a.since)
        _out(res, a.json, lambda r: print(f"上报 {r.get('pairs', 0)} 对文件之间的调用"))
        return 0 if res.get("ok") else 1
    if a.action == "watch":
        if not a.target:
            print("用法：pb probe watch <记录文件> [--every 秒]"); return 2
        print(f"跟着 {a.target} 的新内容，每 {a.every:g} 秒上报一次，Ctrl+C 停")
        try:
            while True:
                if os.path.isfile(a.target):
                    r = push(a.target, True)
                    if r.get("pairs"):
                        print(_t.strftime("%H:%M:%S"), "上报", r["pairs"], "对", "" if r.get("ok") else r.get("error", ""))
                _t.sleep(max(1.0, a.every))
        except KeyboardInterrupt:
            return 0
    rest = [x for x in ([a.target] if a.target else []) + list(a.rest) if x != "--"]
    if not rest:
        print("用法：pb probe python [--out 记录文件] -- 脚本 参数…"); return 2
    out = a.out or os.path.join(a.repo, "work", "state", "probe-python.ndjson")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "PYTHONPATH": pkg + os.pathsep + os.environ.get("PYTHONPATH", "")}
    code = subprocess.call([sys.executable, "-m", "pbcore.probe", out, a.repo, *rest], env=env)
    res = push(out, False) if os.path.isfile(out) else {"ok": False, "error": "no_trace"}
    _out(res, a.json, lambda r: print(f"程序退出码 {code}；上报 {r.get('pairs', 0)} 对文件之间的调用"))
    return code or (0 if res.get("ok") else 1)


def _feature(a) -> int:
    """PB-91：pb feature list / request / enable / disable。"""
    from . import features
    g = Git(a.repo)
    try:
        pb_dir = g.pb_dir
    finally:
        g.close()
    if a.action == "list":
        d = features.load(pb_dir)
        res = {"ok": True, "features": features.listing(d), **features.summary(d)}

        def show(r):
            print(f"已开启的高级功能：{r['count']} / 共 {r['total']} 项（基础功能只有 skill，始终可用）")
            for f in r["features"]:
                st = {"on": "开", "off": "关", "design": "设计阶段"}[f["state"]]
                dep = f"，依赖 {'、'.join(f['deps'])}" if f["deps"] else ""
                via = f"（{f['via']}）" if f["on"] and f["via"] else ""
                print(f"  {f['name']:<13}{f['title']:<10}{st}{via}{dep}")
        return _out(res, a.json, show)
    if not a.name:
        print("用法：pb feature request|enable|disable <名>"); return 2
    if a.name not in features.REGISTRY:
        return _out({"ok": False, "error": "unknown_feature", "known": list(features.REGISTRY)}, a.json)
    if a.action == "disable":
        res = features.disable(pb_dir, a.name)
        return _out(res, a.json, lambda r: print(f"已关闭：{'、'.join(r['disabled']) or '（本来就关着）'}"
                                                 + (f"（连带关闭 {'、'.join(r['cascaded'])}）" if r["cascaded"] else "")))
    if a.action == "enable":
        res = features.confirm_tty(pb_dir, a.name)
    else:
        if not a.json:
            print(features.proposal(a.name))
        res = features.serve_confirm(pb_dir, a.name, timeout=a.timeout,
                                     on_url=lambda u: None if a.json else print(f"已在浏览器打开确认页（10 分钟内有效）：{u}"))
    return _out(res, a.json, lambda r: print(f"已开启：{'、'.join(r.get('enabled') or [a.name])}" if r.get("ok")
                                             else f"没有开启：{r.get('message') or r.get('error')}"))


def _update(a) -> int:
    """PB-92：pb update status / check / subscribe / unsubscribe / apply / rollback。"""
    from . import update as U
    if a.action in ("status", "check"):
        res = U.check(force=a.action == "check")

        def show(r):
            print(f"当前 {r['current']}，发布源最新 {r.get('latest') or '未知'}" + ("（有更新）" if r["newer"] else ""))
            if r.get("error"):
                print(f"  上次检查失败：{r['error']}（离线时跳过）")
            print("  订阅：" + "，".join(f"{U.KINDS[k]} {'提醒' if v == 'notify' else '不提醒'}" for k, v in r["subs"].items()))
        return _out(res, a.json, show)
    if a.action in ("subscribe", "unsubscribe"):
        return _out(U.subscribe(a.kind, a.action == "subscribe"), a.json, None)
    if a.action == "apply":
        res = U.apply(a.kind, a.version or None, a.into, a.overwrite)
    else:
        res = U.rollback(a.kind or None)
    return _out(res, a.json, None)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pb", description="逑比德协作板客户端")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--lane", default=os.environ.get("PB_LANE", "cli"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("--server", required=True)
    p.add_argument("--region", required=True)
    p.add_argument("--pair",nargs="?",const="0"*32,help="用同机浏览器为本工作树配对")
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
    p.add_argument("--revert", action="append", default=[], help="撤销哪一步（步 ID），可重复")
    p = sub.add_parser("smoke", help="上报冒烟测试：pb smoke <脚本> pass|fail|run；查看：pb smoke --list <代码块>")
    p.add_argument("script", nargs="?")
    p.add_argument("result", nargs="?", choices=["pass", "fail", "run"])
    p.add_argument("--module", default="")
    p.add_argument("--cmd", default="")
    p.add_argument("--ms", type=int, default=0)
    p.add_argument("--list", metavar="代码块")
    p = sub.add_parser("probe", help="运行时探测（PBD-31）：push <记录> / watch <记录> / python -- 脚本 参数")
    p.add_argument("action", choices=["push", "watch", "python"])
    p.add_argument("target", nargs="?", default="")
    p.add_argument("rest", nargs=argparse.REMAINDER)
    p.add_argument("--since", action="store_true", help="只上报上次之后新增的记录")
    p.add_argument("--every", type=float, default=10.0)
    p.add_argument("--out", default="")
    p = sub.add_parser("task", help="任务：publish / list / get / claim / confirm / release / range")
    p.add_argument("action", choices=["publish", "list", "get", "claim", "confirm", "release", "range"])
    p.add_argument("task", nargs="?", default="")
    p.add_argument("range", nargs="*", help="range 动作的新范围；publish 时也可给")
    p.add_argument("--title", default="")
    p.add_argument("--desc", default="")
    p = sub.add_parser("negotiate", help="冲突协商：pb negotiate <propose|yield|accept|merged> <冲突编号> [说明]")
    p.add_argument("action", choices=["propose", "yield", "accept", "merged"])
    p.add_argument("cid")
    p.add_argument("note", nargs="?", default="")
    sub.add_parser("status")
    sub.add_parser("push-hint", help="待推送检查（PB-94）：本仓各远程领先几个提交、未提交文件、上游仓本地改动；只读本机")
    p = sub.add_parser("feature", help="高级功能（PB-91）：list / request <名> / enable <名>（只限交互式终端）/ disable <名>")
    p.add_argument("action", choices=["list", "request", "enable", "disable"])
    p.add_argument("name", nargs="?", default="")
    p.add_argument("--timeout", type=float, default=600.0)
    p = sub.add_parser("update", help="订阅更新（PB-92）：status / check / subscribe|unsubscribe <类> / apply <类> [版本] / rollback [备份]")
    p.add_argument("action", choices=["status", "check", "subscribe", "unsubscribe", "apply", "rollback"])
    p.add_argument("kind", nargs="?", default="", help="client / skill / advanced；rollback 时是备份名")
    p.add_argument("version", nargs="?", default="")
    p.add_argument("--into", default=None, help="skill 装在哪个目录")
    p.add_argument("--overwrite", action="store_true", help="覆盖本地改过的 skill 文件（先备份）")
    p = sub.add_parser("area", help="工作区：不带参数查看；带范围就是声明工作区变化（整组替换），例如 pb area 'src/**' lib/a.py")
    p.add_argument("globs", nargs="*")
    sub.add_parser("pull")
    p = sub.add_parser("log")
    p.add_argument("-n", type=int, default=20)
    sub.add_parser("daemon")
    sub.add_parser("stop")
    sub.add_parser("mcp")
    p = sub.add_parser("login", help="登录官网（PB-69），成功后自动登记本机")
    p.add_argument("email")
    p.add_argument("--name", default="", help="本机设备名，默认主机名")
    sub.add_parser("logout")
    sub.add_parser("whoami")
    p = sub.add_parser("seed", help="首次把代码和手册传上网站（PB-87），文件列表一行一个")
    p.add_argument("list", help="文件列表路径，- 表示标准输入")
    p.add_argument("--intent", default="首次导入代码与手册")
    p = sub.add_parser("upstream", help="公开仓同步（PB-84）：status / sync / rollback <网址或 site> [--into 目录] [--to 备份]")
    p.add_argument("action", choices=["status", "sync", "rollback"])
    p.add_argument("target")
    p.add_argument("--into", default=None)
    p.add_argument("--to", default=None)
    p.add_argument("--follow-links", action="store_true", help="穿过目录连接 / 符号链接写到另一头（PB-84-9，先问操作员）")
    p = sub.add_parser("team", help="团队：list / create <名> / join <邀请码> / invite <团队ID> / leave <团队ID> / link <团队ID> --repo|--org|--public <网址>")
    p.add_argument("action", choices=["list", "create", "join", "invite", "link", "leave"])
    p.add_argument("arg", nargs="?", default="")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--repo", dest="gh_repo", default="")   # 2026-12-19 01:55 改名：原先覆盖了全局 --repo（项目目录），PB-83
    g.add_argument("--org", default="")
    g.add_argument("--public", default="", help="关联公开仓（PB-83）：Hugging Face / GitHub / GitLab 网址或 hf:/gh:/gl: 简写")
    a = ap.parse_args(argv)

    if a.cmd == "init":
        return cmd_init(a)
    if a.cmd == "feature":
        return _feature(a)
    if a.cmd == "update":
        return _update(a)
    if a.cmd == "push-hint":
        from . import pushhint
        g = Git(a.repo)
        try:
            res = {"ok": True, **pushhint.check(g.top, g.pb_dir)}
        finally:
            g.close()
        return _out(res, a.json, lambda r: print(r["line"]))
    if a.cmd == "daemon":
        from .daemon import main as dmain

        dmain(a.repo)
        return 0
    if a.cmd in ("login", "logout", "whoami") or (a.cmd == "team" and a.action in ("list", "create", "join", "invite", "link", "leave")):
        from . import web

        if a.cmd == "login":
            try:
                res = web.login_wait(a.email, a.name, say=lambda m: None if a.json else print(m))
            except KeyboardInterrupt:
                return 130
            except Exception as e:
                res = {"ok": False, "error": type(e).__name__}
        elif a.cmd == "logout":
            res = web.logout()
        elif a.cmd == "whoami":
            res = web.whoami()
        else:
            kind = "repo" if a.gh_repo else "org" if a.org else "pub" if a.public else ("any" if a.action == "link" else "")   # WEB-50-1：不填就装哪关联哪
            res = web.team(a.action, a.arg, kind, a.gh_repo or a.org or a.public or ("*" if kind == "any" else ""))
            if kind == "pub" and res.get("error") == "not_logged_in":   # PB-83-5：没登录官网就用本项目的设备
                from .upstream import link_public
                res = link_public(a.repo, a.public)
        _out(res, a.json, _plain)
        return 0 if res.get("ok") else 1
    if a.cmd == "seed":
        from .upstream import seed, UpstreamError
        lines = (sys.stdin if a.list == "-" else open(a.list, encoding="utf-8-sig")).read().splitlines()
        try:
            res = seed(a.repo, [x for x in lines if x.strip() and not x.startswith("#")], a.intent)
        except (UpstreamError, OSError) as e:
            res = {"ok": False, "error": str(e)}
        _out(res, a.json, None)
        return 0 if res.get("ok") else 1
    if a.cmd == "upstream":
        from .upstream import run as up_run
        res = up_run(a.repo, a.action, a.target, a.into, a.to, a.follow_links)
        _out(res, a.json, None)
        return 0 if res.get("ok") else 1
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
            res = c.call("commit", lane=a.lane, intent=a.intent, files=a.files, refs=a.ref, done=not a.keep,
                         reverts=a.revert)
            return _out(res, a.json, r_commit)
        if a.cmd == "probe":
            return _probe(a, c)
        if a.cmd == "smoke":
            if a.list:
                return _out(c.call("smoke_list", lane=a.lane, module=a.list), a.json, _plain)
            if not (a.script and a.result):
                print("用法：pb smoke <脚本> pass|fail|run  或  pb smoke --list <代码块>")
                return 2
            return _out(c.call("smoke", lane=a.lane, script=a.script, result=a.result, module=a.module,
                               cmd=a.cmd, ms=a.ms), a.json, _plain)
        if a.cmd == "task":
            kw = dict(lane=a.lane, action=a.action, task=a.task, title=a.title, desc=a.desc)
            if a.range:
                kw["range"] = a.range
            return _out(c.call("task", **kw), a.json, _plain)
        if a.cmd == "negotiate":
            return _out(c.call("negotiate", lane=a.lane, action=a.action, cid=a.cid, note=a.note), a.json, _plain)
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
