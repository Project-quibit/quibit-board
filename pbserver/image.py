# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""聊天里的图片（PB-105-14、PBS-44-9）和任务附件（PB-113、PBS-56）：原样存在团队沙箱的 chat-img/ 里，库里只记哈希和尺寸。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import time

MAX_BYTES = 50 * 1024 * 1024
MAX_THUMB, THUMB_SIDE = 64 * 1024, 512
TEAM_BYTES = 2 * 1024 ** 3
DISK_FREE = 10 * 1024 ** 3
PER_MSG = 4
TASK_KEEP = 7 * 86400              # 任务充分验证后附件再留多久（PBS-56-5）
ORPHAN = 86400                      # 传了没发出去的，一天后删
CHUNK = 512 * 1024                  # 设备经 WebSocket 分片上传，每片最多多大

SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_img (
  region TEXT NOT NULL, hash TEXT NOT NULL, mime TEXT NOT NULL, w INTEGER, h INTEGER, size INTEGER NOT NULL,
  thumb TEXT, account TEXT NOT NULL, t REAL NOT NULL, PRIMARY KEY(region, hash)
);
"""
HASH = re.compile(r"[0-9a-f]{32}")


def _svg(b: bytes):
    """SVG 必须以 <svg 开头（前面只允许 XML 声明和注释），不许有实体定义；尺寸取 width/height 或 viewBox。"""
    try:
        s = b[:65536].decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    if "<!ENTITY" in s.upper():
        return None
    head = re.sub(r"\A(\s|<\?xml[^>]*\?>|<!--.*?-->|<!DOCTYPE svg[^>\[]*>)*", "", s, flags=re.S)
    m = re.match(r"<svg\b([^>]*)>", head, re.S)
    if not m:
        return None
    a = m[1]

    def num(k):
        x = re.search(r'\b%s\s*=\s*["\']\s*([\d.]+)\s*(px)?\s*["\']' % k, a)
        return int(float(x[1])) if x else 0
    w, h = num("width"), num("height")
    if not (w and h):
        v = re.search(r'\bviewBox\s*=\s*["\']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', a)
        w, h = (int(float(v[1])), int(float(v[2]))) if v else (0, 0)
    return ("image/svg+xml", w, h)


def sniff(b: bytes):
    """认文件头，返回 (类型, 宽, 高)；认不出返回 None。宽高认不出时为 0。"""
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n" and b[12:16] == b"IHDR":
            return ("image/png", *struct.unpack(">II", b[16:24]))
        if b[:6] in (b"GIF87a", b"GIF89a"):
            return ("image/gif", *struct.unpack("<HH", b[6:10]))
        if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
            k = b[12:16]
            if k == b"VP8X":
                return ("image/webp", 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little"))
            if k == b"VP8 " and b[23:26] == b"\x9d\x01\x2a":
                w, h = struct.unpack("<HH", b[26:30])
                return ("image/webp", w & 0x3FFF, h & 0x3FFF)
            if k == b"VP8L" and b[20] == 0x2F:
                n = struct.unpack("<I", b[21:25])[0]
                return ("image/webp", (n & 0x3FFF) + 1, ((n >> 14) & 0x3FFF) + 1)
            return None
        if b[4:8] == b"ftyp" and b[8:12] in (b"avif", b"avis"):
            return ("image/avif", *_ispe(b))
        if b[:2] == b"BM" and len(b) >= 26:
            w, h = struct.unpack("<ii", b[18:26])
            return ("image/bmp", abs(w), abs(h))
        if b[:3] == b"\xff\xd8\xff":
            i = 2
            while i + 9 < len(b) and b[i] == 0xFF:
                m = b[i + 1]
                if m == 0xFF:
                    i += 1
                    continue
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9])
                    return ("image/jpeg", w, h)
                i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
            return ("image/jpeg", 0, 0)
    except (struct.error, IndexError):
        return None
    return _svg(b) if b[:1] in (b"<", b"\xef", b" ", b"\n", b"\r", b"\t") else None


def video(b: bytes):
    """任务附件的视频（PBS-56-2）：只认浏览器能放的 MP4 类、QuickTime、WebM。"""
    if b[4:8] == b"ftyp":
        k = b[8:12]
        if k == b"qt  ":
            return ("video/quicktime", 0, 0)
        if k[:3] in (b"iso", b"mp4", b"avc", b"M4V", b"3gp") or k in (b"dash", b"MSNV", b"f4v "):
            return ("video/mp4", 0, 0)
    if b[:4] == b"\x1a\x45\xdf\xa3" and b"webm" in b[:64]:
        return ("video/webm", 0, 0)
    return None


def _ispe(b: bytes):
    """AVIF：宽高在 ispe 框里。"""
    i = b.find(b"ispe", 0, 65536)
    return struct.unpack(">II", b[i + 8:i + 16]) if i >= 4 and len(b) >= i + 16 else (0, 0)


def _sandbox(store, region):
    return store.sandbox(store._org_of(region) or "")


def begin(store, region, account) -> dict:
    """开始收一张图：检查身份、组织策略、团队用量、磁盘；返回临时文件路径。"""
    db = store._t(region)
    if db is None or not account or not store.can_access(account, region):
        return {"ok": False, "error": "not_member"}
    if store.self_host(region)["effective"]:
        return {"ok": False, "error": "self_host"}
    sb = _sandbox(store, region)
    if sb is None:
        return {"ok": False, "error": "off"}
    if db.execute("SELECT COALESCE(SUM(size),0) FROM chat_img").fetchone()[0] >= TEAM_BYTES:
        return {"ok": False, "error": "full_team", "limit": TEAM_BYTES}
    tmp = sb.path(f"chat-img/up-{os.urandom(8).hex()}", mkdir=True)
    if shutil.disk_usage(os.path.dirname(tmp)).free < DISK_FREE:
        return {"ok": False, "error": "disk"}
    return {"ok": True, "tmp": tmp}


def finish(store, region, account, tmp, digest, size, thumb: bytes | None, now=None, task=False) -> dict:
    """收完：核对文件头、大小和预览图，按哈希放好（同一张图只存一份）。不合格就删掉临时文件。"""
    now = time.time() if now is None else now
    try:
        if size > MAX_BYTES:
            return {"ok": False, "error": "too_big", "limit": MAX_BYTES}
        with open(tmp, "rb") as f:
            head = f.read(65536)
        k = sniff(head) or (video(head) if task else None)
        if k is None or size <= 0:
            return {"ok": False, "error": "bad_image"}
        tk = None
        if thumb:
            tk = sniff(thumb)
            if (len(thumb) > MAX_THUMB or tk is None or tk[0] == "image/svg+xml"
                    or not (0 < tk[1] <= THUMB_SIDE and 0 < tk[2] <= THUMB_SIDE)):
                return {"ok": False, "error": "bad_image"}
        db, sb, h = store._t(region), _sandbox(store, region), digest[:32]
        old = db.execute("SELECT thumb FROM chat_img WHERE region=? AND hash=?", (region, h)).fetchone()
        dst = sb.path(f"chat-img/{h}")
        if old is None or not os.path.exists(dst):
            os.replace(tmp, dst)
        if tk and not (old and old["thumb"]):
            with open(sb.path(f"chat-img/{h}.t"), "wb") as f:
                f.write(thumb)
        if old is None:
            db.execute("INSERT INTO chat_img VALUES (?,?,?,?,?,?,?,?,?)",
                       (region, h, k[0], k[1], k[2], size, tk[0] if tk else None, account, now))
        else:
            db.execute("UPDATE chat_img SET t=?, thumb=COALESCE(thumb, ?) WHERE region=? AND hash=?",
                       (now, tk[0] if tk else None, region, h))
        return {"ok": True, "hash": h, "size": size, "mime": k[0]}
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def drop(tmp) -> None:
    try:
        os.unlink(tmp)
    except OSError:
        pass


def put(store, region, account, data: bytes, thumb: bytes | None = None, now=None, task=False) -> dict:
    """测试和管理命令用：一次给齐。"""
    b = begin(store, region, account)
    if not b["ok"]:
        return b
    with open(b["tmp"], "wb") as f:
        f.write(data)
    return finish(store, region, account, b["tmp"], hashlib.sha256(data).hexdigest(), len(data), thumb, now, task)


def check(store, region, hashes, task=False) -> list | None:
    """发消息、发任务时带的文件：都得是本区域已经传上来的；聊天不收视频。"""
    if not isinstance(hashes, list) or len(hashes) > PER_MSG or not all(isinstance(x, str) and HASH.fullmatch(x) for x in hashes):
        return None
    if not hashes:
        return []
    db = store._t(region)
    rows = {r["hash"] for r in db.execute(
        "SELECT hash FROM chat_img WHERE region=? AND hash IN (%s)" % ",".join("?" * len(hashes))
        + ("" if task else " AND mime NOT LIKE 'video/%'"), (region, *hashes))}
    return list(dict.fromkeys(hashes)) if rows >= set(hashes) else None


def touch(store, region, hashes, now) -> None:
    for h in hashes:
        store._t(region).execute("UPDATE chat_img SET t=MAX(t, ?) WHERE region=? AND hash=?", (now, region, h))


def info(store, region, hashes) -> list:
    if not hashes:
        return []
    rows = {r["hash"]: r for r in store._t(region).execute(
        "SELECT hash, mime, w, h, size, thumb FROM chat_img WHERE region=? AND hash IN (%s)" % ",".join("?" * len(hashes)), (region, *hashes))}
    return [{"h": h, "w": rows[h]["w"] or 0, "ht": rows[h]["h"] or 0, "b": rows[h]["size"], "k": rows[h]["mime"], "p": bool(rows[h]["thumb"])}
            for h in hashes if h in rows]


def path(store, region, h, thumb=False):
    """取图：(类型, 文件路径)；没有返回 None。"""
    if not HASH.fullmatch(h or "") or store._t(region) is None:
        return None
    r = store._t(region).execute("SELECT mime, thumb FROM chat_img WHERE region=? AND hash=?", (region, h)).fetchone()
    if r is None or (thumb and not r["thumb"]):
        return None
    sb = _sandbox(store, region)
    p = sb.path(f"chat-img/{h}" + (".t" if thumb else ""))
    return (r["thumb"] if thumb else r["mime"], p) if os.path.isfile(p) else None


def task_file(store, region, m) -> dict:
    """PBS-56-4：分段取任务附件，只给这条任务带着的。"""
    db, h, off, task = store._t(region), m.get("h"), m.get("off"), m.get("task")
    r = db.execute("SELECT img FROM board_tasks WHERE region=? AND task=?", (region, task if isinstance(task, str) else "")).fetchone()
    got = path(store, region, h) if r and isinstance(h, str) and h in json.loads(r["img"] or "[]") else None
    if got is None or type(off) is not int or off < 0:
        return {"ok": False, "error": "no_file"}
    with open(got[1], "rb") as f:
        f.seek(off)
        return {"ok": True, "data": f.read(CHUNK), "size": os.path.getsize(got[1])}


def sweep(store, org, db, now) -> None:
    """没被任何消息和任务用到的图：传上来一天还没发出，或消息已过期，删掉。"""
    used = set()
    for r in db.execute("SELECT img FROM chat WHERE img IS NOT NULL"):
        used.update(json.loads(r["img"]))
    for r in db.execute("SELECT img FROM board_tasks WHERE img IS NOT NULL AND (state IS NULL OR state!='verified' OR state_at>?)", (now - TASK_KEEP,)):
        used.update(json.loads(r["img"]))             # PBS-56-5
    sb = store.sandbox(org)
    for r in db.execute("SELECT region, hash FROM chat_img WHERE t<=?", (now - ORPHAN,)).fetchall():
        if r["hash"] in used:
            continue
        db.execute("DELETE FROM chat_img WHERE region=? AND hash=?", (r["region"], r["hash"]))
        for suf in ("", ".t"):
            if sb:
                drop(sb.path(f"chat-img/{r['hash']}{suf}"))
    d = sb.path("chat-img") if sb else ""
    for n in os.listdir(d) if d and os.path.isdir(d) else []:   # 上传到一半断掉留下的临时文件
        if n.startswith("up-") and os.path.getmtime(os.path.join(d, n)) < now - 3600:
            drop(os.path.join(d, n))


def forget(store, account, now=None) -> None:
    """注销账号：这个人传的、已经没有消息在用的图删掉（chat.forget 先删了他的消息）。"""
    for org in [r["org_id"] for r in store.db.execute("SELECT org_id FROM teams").fetchall()]:
        db = store._team_by_org(org)
        if db is None:
            continue
        mine = {r["hash"] for r in db.execute("SELECT hash FROM chat_img WHERE account=?", (account,))}
        for r in db.execute("SELECT rowid AS n, img FROM board_tasks WHERE img IS NOT NULL").fetchall():   # PBS-56-5
            old = json.loads(r["img"])
            if mine & set(old):
                db.execute("UPDATE board_tasks SET img=? WHERE rowid=?", (json.dumps([h for h in old if h not in mine]), r["n"]))
        db.execute("UPDATE chat_img SET t=0 WHERE account=?", (account,))
        sweep(store, org, db, time.time() if now is None else now)
