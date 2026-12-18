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
    {"name": "sync_pull", "description": "拉取其他机器的步（免费版只同步元数据，不写文件）。",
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
    {"name": "status", "description": "查看连接、空位、租约、发件箱、冲突和提醒。",
     "inputSchema": {"type": "object", "properties": {}}},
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
