# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""收发（CA-1-1）：主动连服务器，寄出发件箱、取信、交给调度端或节点端。"""

from __future__ import annotations

import asyncio
import sys
import time

from pb import thesis
from pb.thesis import Fail

ACTIVE, IDLE, RETRY = 2, 10, (5, 60)
log = lambda *a: print(time.strftime("%m-%d %H:%M:%S"), *a, file=sys.stderr, flush=True)


class Link(thesis.Link):
    kind = "compute"


async def exchange(call, actor, role, ack) -> list:
    """寄完再取一轮。返回下一轮要确认的编号：处理并落盘之后才确认。"""
    for n, doc in actor.outbox():
        try:
            await call("post", doc=doc)
        except Fail as e:
            if e.res["error"] in ("offline", "box_full"):
                raise
            log("这封信寄不出去，丢弃：", e.res["error"])
        actor.sent(n)
    done = []
    for n, doc in (await call("take", role=role, ack=ack))["items"]:
        try:
            r = await asyncio.to_thread(actor.handle, doc) if role == "node" else actor.handle(doc)
            if r not in ("ok", "seen", "old"):
                log("没有接受一封信：", r)
        except Exception as e:                  # 一封坏信不能让整个进程停下
            log("处理一封信时出错，跳过：", type(e).__name__)
        done.append(n)
    return done


async def upload(call, node) -> bool:
    """传几块结果就回去处理别的，免得心跳和取消被大文件堵住。还有没传完的返回 True。"""
    for _ in range(8):
        p = await asyncio.to_thread(node.next_put)
        if p is None:
            return False
        try:
            r = await call("put", **p)
        except Fail as e:
            if e.res["error"] == "offline":
                raise
            log("结果没有传上去：", e.res["error"])
            await asyncio.to_thread(node.put_bad, p, e.res["error"])
        else:
            await asyncio.to_thread(node.put_ok, p, r)
    return True


async def _think(actor):
    job = actor.think()
    if job:
        ask, use = job
        try:
            log("参谋：", use(await asyncio.to_thread(ask)) or "没有可用的建议")
        except Exception as e:                  # CA-8-3：参谋出什么错都不影响调度
            log("参谋没有给出可用的回复：", type(e).__name__)


async def serve(pb_dir, actor, role, reload=lambda: None, stop=None):
    """一直运行，直到 stop 被设置。"""
    stop, wait, thinking = stop or asyncio.Event(), RETRY[0], None

    async def nap(s):
        try:
            await asyncio.wait_for(stop.wait(), s)
        except asyncio.TimeoutError:
            pass
    while not stop.is_set():
        try:
            async with Link(pb_dir) as call:
                actor.linked()
                log("已连接")
                ack = []
                while not stop.is_set():
                    reload()
                    if role == "node":
                        await asyncio.to_thread(actor.step)
                    ack = await exchange(call, actor, role, ack)
                    more = role == "node" and await upload(call, actor)
                    wait = RETRY[0]
                    if role == "agent":
                        actor.tick()
                        if thinking is None or thinking.done():
                            thinking = asyncio.create_task(_think(actor))
                    if not ack and not more and not (role == "agent" and actor.outbox()):
                        await nap(ACTIVE if actor.busy() else IDLE)
        except Fail as e:
            log("连接中断，稍后重试：", e.res["error"])
        until = time.monotonic() + wait
        wait = min(wait * 2, RETRY[1])
        while not stop.is_set() and time.monotonic() < until:   # 断线时节点照样看着正在跑的任务
            if role == "node":
                await asyncio.to_thread(actor.step)
            await nap(ACTIVE)
