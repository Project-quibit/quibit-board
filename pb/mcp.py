# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""最小可用的 stdio MCP 服务（PBC-2）：每行一条 JSON-RPC 2.0 消息。"""

from __future__ import annotations

import json
import os
import sys

from .ipc import Client, DaemonUnavailable

PROTOCOL_VERSION = "2025-06-18"

_FILES = {"type": "array", "items": {"type": "string"}, "description": "仓库内相对路径"}

TOOLS = [
    {"name": "intent_declare", "description": "声明这一步的意图和准备改的文件，同时申请租约。同一文件别人也在改时只提醒（also_editing），不拒绝；只有改到同一行才会生成冲突单。",
     "inputSchema": {"type": "object", "properties": {
         "intent": {"type": "string"}, "files": _FILES,
         "mode": {"type": "string", "enum": ["exclusive", "shared"]}}, "required": ["intent"]}},
    {"name": "step_commit", "description": "上报一步：意图和改过的文件。只写本地，立即返回。",
     "inputSchema": {"type": "object", "properties": {
         "intent": {"type": "string"}, "files": _FILES, "refs": {"type": "array", "items": {"type": "string"}},
         "done": {"type": "boolean", "description": "完成后释放这些文件的租约，默认 true"},
         "reverts": {"type": "array", "items": {"type": "string"},
                     "description": "撤销哪几步（步 ID，十六进制）；撤销是新的一步，原步保留（PBG-33-16）"}},
         "required": ["intent"]}},
    {"name": "sync_pull", "description": "拉取其他机器的步（在步间应用已验签的文本补丁，返回 changes，冲突保留原文）。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "area_declare", "description": "声明工作区变化（PB-50）。只能在本机的工作区内改文件。要改范围外的文件，"
                                          "先声明一次把它们包含进来，改完再声明一次改回去。每次声明之间有冷却。"
                                          "不带 globs 就是查看当前工作区。",
     "inputSchema": {"type": "object", "properties": {
         "globs": {"type": "array", "items": {"type": "string"},
                   "description": "新的工作区（整组替换），例如 [\"src/net/**\", \"lib/util.py\"]；整个区域用 [\"**\"]"}}}},
    {"name": "smoke_report", "description": "上报一次冒烟测试：跑了哪个测试脚本、结果、用的命令。构建完成的模块在大屏上能看到用过的脚本。"
                                          "每跑完一个冒烟测试脚本就调用一次，失败也要报。",
     "inputSchema": {"type": "object", "properties": {
         "module":{"type":"string","description":"代码块标识，默认取脚本目录"},
         "script": {"type": "string", "description": "测试脚本在仓库里的相对路径"},
         "result": {"type": "string", "enum": ["pass", "fail", "run"]},
         "cmd": {"type": "string", "description": "实际运行的命令（不要带密钥）"},
         "ms": {"type": "integer", "description": "耗时毫秒"}}, "required": ["script", "result"]}},
    {"name": "smoke_list", "description": "查看某个代码块最近两次冒烟测试（PB-59）。",
     "inputSchema": {"type": "object", "properties": {"module": {"type": "string"}}, "required": ["module"]}},
    {"name":"task_update","description":"发布、列出、查询、领取或加入、确认、退出任务，或改任务范围。领取后立刻向操作员确认再执行。"
                                      "list 不需要 task；range 只有发布者和任务成员能改。",
     "inputSchema":{"type":"object","properties":{
         "action":{"type":"string","enum":["publish","list","get","claim","confirm","release","range"]},
         "task":{"type":"string"},"title":{"type":"string"},
         "desc":{"type":"string","description":"任务说明（publish 用）"},
         "range":{"type":"array","items":{"type":"string"},"description":"任务范围：模块名或路径 glob（publish、range 用）"}},
         "required":["action"]}},
    {"name":"conflict_negotiate","description":"按冲突编号协商。propose 提议，yield 主动让出，accept 接受对方让出，merged 双方合并完成。",
     "inputSchema":{"type":"object","properties":{"action":{"type":"string","enum":["propose","yield","accept","merged"]},
     "cid":{"type":"string"},"note":{"type":"string"}},"required":["action","cid"]}},
    {"name": "status", "description": "查看连接、空位、租约、发件箱、冲突、提醒，以及 push（待推送：各远程领先几个提交、未提交文件、上游仓本地改动）。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "web_login", "description": "登录 quibit.work 官网（PB-69，Cookie 会话 30 天）。start 返回发信说明，必须转告操作员由他本人发信；"
                                       "发完后反复调用 poll 直到 state 不是 pending。成功后自动登记本机。也可 whoami、logout。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["start", "poll", "whoami", "logout"]},
         "email": {"type": "string", "description": "start 用：操作员的邮箱"},
         "device_name": {"type": "string"}}, "required": ["action"]}},
    {"name": "team_manage", "description": "官网团队：list 列出；create 建队（arg=团队名）；join 用邀请码入队（arg=邀请码）；"
                                         "invite 生成邀请码（arg=团队 ID）；leave 退出团队（arg=团队 ID，先向操作员确认；24 小时内可凭原邀请码回来一次）；link 把团队关联到 GitHub（arg=团队 ID；kind 省略或 any 时装在哪里就关联哪里，也可 kind=repo|org 加 name），返回的安装链接交给操作员打开；kind=pub 加 name=公开仓网址（Hugging Face / GitHub / GitLab）关联只读的上游或资源仓，立即生效，重复调用即刷新最新提交。需要先 web_login。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["list", "create", "join", "invite", "leave", "link"]},
         "arg": {"type": "string"}, "kind": {"type": "string", "enum": ["repo", "org", "any", "pub"], "description": "link 用；any（默认）= 装在哪里就关联哪里；pub = 公开仓"},
         "name": {"type": "string", "description": "owner/仓库、组织名，或 kind=pub 时的公开仓网址"}}, "required": ["action"]}},
    {"name": "upstream", "description": "公开仓与本地目录同步（PB-84）：seed 把已有的代码和手册首次传上网站（PB-87）；name=site 时从网站读回；status 只预览；sync 新覆盖旧，被覆盖或删除的本地旧版先存成备份提交、再记一步；rollback 回到某个备份。"
                                       "本地较新的文件不动，只列出来。预览里 big=true（超过 200 个文件或 1 GB）时先给操作员看、征得同意再 sync。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["status", "sync", "rollback", "seed"]},
         "name": {"type": "string", "description": "公开仓网址或 hf:/gh:/gl: 简写；site 表示网站本身（从网站读回代码和手册）"},
         "files": {"type": "array", "items": {"type": "string"}, "description": "seed 用：要首次传上网站的代码和手册文件（不含美术资源）"},
         "into": {"type": "string", "description": "项目里的目标目录，第一次必填，之后沿用"},
         "to": {"type": "string", "description": "rollback 用：备份提交，省略为最近一次"},
         "follow_links": {"type": "boolean", "description": "穿过目录连接写到另一头，操作员同意后才用（PB-84-9）"}}, "required": ["action"]}},
    {"name": "feature_manage", "description": "高级功能逐项开关（PB-91）。list 查看；request 向操作员提议开启某一项："
                                          "返回提议内容和本机确认页地址，把提议原样转告操作员，由操作员本人在浏览器里点同意；"
                                          "disable 关闭（随时可以，不需要确认）。没有开启动作：只有操作员能开。一次只提议一项。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["list", "request", "disable"]},
         "name": {"type": "string", "description": "功能名，如 sync、tasks、probe"}}, "required": ["action"]}},
    {"name": "client_update", "description": "订阅更新（PB-92）：status 查看，check 立即检查发布源。有更新时原样转告操作员；"
                                           "只有操作员明确说「更新」时才在命令行执行 pb update apply。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["status", "check"]}}, "required": ["action"]}},
]

# 工具名只用字母、数字和下划线（PBA-8-4，2026-12-18 14:30 定）：OpenAI 的工具名不允许点号，Cursor 会过滤掉带点号的工具。
# PB-4 里带点号的名字只作协议方法名；旧的点号名仍然接受，但不再出现在 tools/list 里。
OPS = {"intent_declare": "declare", "step_commit": "commit", "sync_pull": "pull", "area_declare": "area",
       "smoke_report": "smoke", "smoke_list": "smoke_list", "task_update":"task", "conflict_negotiate":"negotiate", "status": "status"}
OPS.update({k.replace("_", ".", 1): v for k, v in OPS.items() if "_" in k})


def handle(req: dict, client: Client, lane: str):
    method = req.get("method")
    if method == "initialize":
        return {"protocolVersion": req.get("params", {}).get("protocolVersion", PROTOCOL_VERSION),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "pb", "version": "0.1"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        p = req.get("params", {})
        if p.get("name") == "upstream":   # PB-84：本机直接做，不经守护进程
            from .upstream import run as up_run
            g = dict(p.get("arguments") or {})
            if g.get("action") == "seed":
                from .upstream import seed
                try:
                    res = seed(client.repo, list(g.get("files") or []))
                except Exception as e:
                    res = {"ok": False, "error": str(e) or type(e).__name__}
            else:
                res = up_run(client.repo, g.get("action") or "", g.get("name") or "", g.get("into"), g.get("to"), g.get("follow_links"))
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "isError": not res.get("ok")}
        if p.get("name") in ("feature_manage", "client_update"):   # PB-91 / PB-92：本机文件，不经守护进程
            g = dict(p.get("arguments") or {})
            res = _local_tool(p["name"], g, client.repo)
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                    "isError": not res.get("ok", True)}
        if p.get("name") in ("web_login", "team_manage"):   # PB-69：直接调官网，不经守护进程
            from . import web
            g = dict(p.get("arguments") or {})
            try:
                if p["name"] == "web_login":
                    act = g.get("action")
                    res = (web.login_start(g.get("email") or "") if act == "start" else
                           web.login_poll(g.get("device_name") or "") if act == "poll" else
                           web.whoami() if act == "whoami" else web.logout() if act == "logout" else
                           {"ok": False, "error": "bad_action"})
                else:
                    res = web.team(g.get("action") or "", g.get("arg") or "", g.get("kind") or "", g.get("name") or "")
                    if g.get("kind") == "pub" and res.get("error") == "not_logged_in":   # PB-83-5
                        from .upstream import link_public
                        res = link_public(client.repo, g.get("name") or "")
            except Exception as e:
                res = {"ok": False, "error": type(e).__name__}
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                    "isError": not res.get("ok", True)}
        op = OPS.get(p.get("name"))
        if op is None:
            raise ValueError(f"unknown tool {p.get('name')}")
        args = dict(p.get("arguments") or {})
        args["lane"] = lane
        try:
            res = client.call(op, **args)
        except (DaemonUnavailable, OSError) as e:
            res = {"ok": False, "state": "offline", "error": f"本机守护进程不可用：{e}"}
            client.close()
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "isError": not res.get("ok", True)}
    raise LookupError(method)


_PENDING = {}   # 功能名 -> 确认页地址（确认页在本进程的线程里等操作员）


def _local_tool(name: str, g: dict, repo: str) -> dict:
    if name == "client_update":
        from . import update as U
        return U.check(force=g.get("action") == "check")
    import threading
    from . import features
    from .gitlayer import Git
    gg = Git(repo)
    try:
        pb_dir = gg.pb_dir
    finally:
        gg.close()
    act, n = g.get("action"), g.get("name") or ""
    if act == "list":
        d = features.load(pb_dir)
        return {"ok": True, "features": features.listing(d), **features.summary(d)}
    if n not in features.REGISTRY:
        return {"ok": False, "error": "unknown_feature", "known": list(features.REGISTRY)}
    if act == "disable":
        return features.disable(pb_dir, n)
    if act != "request":
        return {"ok": False, "error": "bad_action"}
    r = features.check_enable(features.load(pb_dir), n)
    if r is not None:
        return r
    if n in _PENDING:
        return {"ok": True, "pending": True, "url": _PENDING[n], "proposal": features.proposal(n)}
    got = threading.Event()

    def run():
        try:
            features.serve_confirm(pb_dir, n, on_url=lambda u: (_PENDING.__setitem__(n, u), got.set()))
        finally:
            _PENDING.pop(n, None)
            got.set()
    threading.Thread(target=run, daemon=True).start()
    got.wait(5)
    return {"ok": True, "pending": True, "url": _PENDING.get(n), "proposal": features.proposal(n),
            "agent_message": "把 proposal 原样转告操作员；确认页已在本机浏览器打开，10 分钟内由操作员本人点同意。"
                             "之后用 action=list 查看是否已开启。"}


def serve(repo: str, stdin=None, stdout=None) -> int:
    if stdin is None:
        sys.stdin.reconfigure(encoding="utf-8")
        stdin = sys.stdin
    if stdout is None:
        sys.stdout.reconfigure(encoding="utf-8")
        stdout = sys.stdout
    lane = "mcp-" + os.urandom(3).hex()
    client = Client(repo)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if "id" not in req:  # 通知
            continue
        try:
            resp = {"jsonrpc": "2.0", "id": req["id"], "result": handle(req, client, lane)}
        except LookupError as e:
            resp = {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": f"method not found: {e}"}}
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32603, "message": str(e)}}
        stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        stdout.flush()
    client.close()
    return 0
