# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-80. Authorize a worktree device using the operator's browser."""
import asyncio
import os
import re
import time
import webbrowser

from pbcore import objects as O
from .localstore import load_or_create_key
from .netclient import Conn


async def authorize(g,cfg,request):
    region=cfg["region"]
    if (cfg["server"]!="wss://quibit.work/pbg" or not re.fullmatch("t[0-9a-f]{12}-main",region)
            or not re.fullmatch("[0-9a-f]{32}",request)):
        raise ValueError("invalid pairing target")
    priv=load_or_create_key(g.pb_dir)
    pub=O.pub_bytes(priv)
    mid=O.machine_id_from_pub(pub)
    async def registered():
        conn=Conn(cfg["server"],priv)
        try:
            welcome=await conn.connect(timeout=6)
            return any(r["id"]==region for r in welcome.get("regions",[]))
        except Exception:
            return False
        finally:
            if conn.ws is not None:
                await conn.close()
    if not await registered():
        sig=O.sign(priv,f"quibit-pair-v1:{region}:{request}".encode())
        payload=f"{request}.{pub.hex()}.{sig.hex()}"
        url=f"https://quibit.work/board/t/{region[:-5]}#pair={payload}"
        print("浏览器配对中，设备公钥前缀 "+pub.hex()[:12],flush=True)
        if not webbrowser.open(url):
            raise ValueError("无法打开浏览器，请在本机交互会话重试")
        end=time.monotonic()+180
        while time.monotonic()<end:
            await asyncio.sleep(3)
            if await registered():
                break
        else:
            raise ValueError("未完成授权。请用已登录的默认浏览器重新复制接入指令。")
    index=g.shadow_index(region,mid)
    if not os.path.exists(index):
        # Do not report work that predates enrollment.
        g.shadow_init(index)
        g.shadow_add_all(index,[])
    cfg["paired"]=True
    return priv
