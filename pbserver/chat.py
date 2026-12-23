# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""大屏聊天频道（PB-105、PBS-44）：「全局」加每个已声明的工作区，按工作区和接收选项分发给设备。"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata

from . import image, member

KEEP = 7 * 86400        # 保存多久
CATCH_UP = 86400        # 离线补送多久以内的
SHOW = 30               # 大屏每个频道显示几条
MAX_TEXT = 500
RATE = 10               # 每个账号每分钟几条
MODES = ("off", "area", "all", "global")

SCHEMA = """
CREATE TABLE IF NOT EXISTS chat (
  id INTEGER PRIMARY KEY AUTOINCREMENT, region TEXT NOT NULL, ch TEXT NOT NULL, globs TEXT NOT NULL,
  account TEXT NOT NULL, text TEXT NOT NULL, voice INTEGER NOT NULL DEFAULT 0, t REAL NOT NULL, dst TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_region ON chat(region, ch, id);
CREATE TABLE IF NOT EXISTS chat_got (id INTEGER, machine TEXT, t REAL, PRIMARY KEY(id, machine));
CREATE TABLE IF NOT EXISTS chat_mode (region TEXT, machine TEXT, mode TEXT NOT NULL, t REAL, PRIMARY KEY(region, machine));
""" + image.SCHEMA


def migrate(t) -> None:
    if "img" not in {r[1] for r in t.execute("PRAGMA table_info(chat)")}:   # PBS-44-9
        t.execute("ALTER TABLE chat ADD COLUMN img TEXT")
    if "own" not in {r[1] for r in t.execute("PRAGMA table_info(chat_mode)")}:   # PBS-46-2
        t.execute("ALTER TABLE chat_mode ADD COLUMN own INTEGER NOT NULL DEFAULT 0")


def key(globs) -> str:
    g = sorted(set(globs or ["**"]))
    return "all" if "**" in g else hashlib.sha256("\n".join(g).encode()).hexdigest()[:16]


_PUA = 0x10FF00          # 清理时临时用的占位区，用户输入里的这一小段先去掉
_HIDE = {0xE0000 + i: _PUA + i for i in range(128)}
FLAG = re.compile("(?<=\U0001f3f4)\U000e0067\U000e0062(?:\U000e0065\U000e006e\U000e0067|\U000e0073\U000e0063\U000e0074|\U000e0077\U000e006c\U000e0073)\U000e007f")
# 控制字符、代理项、方向控制、零宽空格等隐形格式符、标签字符、非字符
BAD = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\xad\u034f\u061c\u180b-\u180f\u200b\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff"
                 "\ufff0-\ufffb\ufdd0-\ufdef\ud800-\udfff\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e00ff\U000e01f0-\U000e0fff"
                 + "".join(chr(p * 0x10000 + x) for p in range(17) for x in (0xFFFE, 0xFFFF)) + "]")
VS_OK = re.compile("(.?)([\ufe00-\ufe0f\U000e0100-\U000e01ef])[\ufe00-\ufe0f\U000e0100-\U000e01ef]*", re.S)
BLANK = re.compile("[\\s\u115f\u1160\u200c\u200d\u2800\u3164\uffa0\ufe00-\ufe0f\U000e0100-\U000e01ef]+")


def clean(text) -> str:
    """PBS-44-8：合法文字和 emoji 都留着（包括本机字库还不认识的新 emoji），只去掉控制字符、改变方向的和能藏字的隐形字符。"""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\r\n?|[\x0b\x0c\x85\u2028\u2029]", "\n", text).replace("\t", " ")
    text = FLAG.sub(lambda m: m[0].translate(_HIDE), text)          # 三面子区域旗用到标签字符，先换成占位再清理
    text = VS_OK.sub(lambda m: m[0] if m[2] < "\U000e0100" or unicodedata.category(m[1]) == "Lo" else m[1], BAD.sub("", text))
    text = re.sub("[%s-%s]" % (chr(_PUA), chr(_PUA + 127)), lambda m: chr(ord(m[0]) - _PUA + 0xE0000), text)
    text = re.sub(r"\n{3,}", "\n\n", re.sub("([\u200c\u200d])[\u200c\u200d]+", r"\1", text)).strip()
    return text if BLANK.sub("", text) else ""


def _devices(store, region) -> list:
    """本区域能用的设备：(设备, 账号, 设备名)。"""
    rows = store.db.execute(
        "SELECT d.machine_id m, d.account_id a, d.name n FROM devices d JOIN org_members o ON o.account_id=d.account_id "
        "WHERE o.org_id=? AND d.revoked_at IS NULL ORDER BY d.machine_id", (store._org_of(region),)).fetchall()
    return [(r["m"], r["a"], r["n"]) for r in rows if store.scope(r["m"]) in (None, region)]


def _areas(store, region) -> dict:
    return {a["machine"]: sorted(set(a["globs"] or ["**"])) for a in store.areas_list(region)}


def _name(store, account, devs=()) -> str:
    return member.show_name(store.db, account, next((n for _, a, n in devs if a == account and n), ""))   # PBS-55


def channels(store, region, devs=None, areas=None) -> list:
    """全局排第一，后面是全部已声明的工作区；范围完全相同的设备合成一个频道。"""
    devs = _devices(store, region) if devs is None else devs
    areas = _areas(store, region) if areas is None else areas
    out = {"all": {"ch": "all", "globs": ["**"], "who": []}}
    for m, a, _ in devs:
        g = areas.get(m, ["**"])
        c = out.setdefault(key(g), {"ch": key(g), "globs": g, "who": []})
        c["who"].append(m)
    return [out["all"]] + sorted((c for k, c in out.items() if k != "all"), key=lambda c: c["globs"])


def targets(store, region, ch, account, devs, areas, machine=None) -> list:
    """该收到这条消息的设备（PBS-44-4）：工作区相符、接收选项相符、不是发言人自己的。"""
    off = {r["machine"]: r["at"] for r in store.db.execute(
        "SELECT machine, at FROM p2p_state WHERE org=? AND server_off=1", (store._org_of(region),))}
    rows = [r for r in store._t(region).execute("SELECT machine, mode, t, own FROM chat_mode WHERE region=?", (region,))
            if off.get(r["machine"], 0) <= r["t"]]    # 报告之后又关了与服务器数据交换的，收不到
    modes = {r["machine"]: r["mode"] for r in rows}
    owns = {r["machine"] for r in rows if r["own"]}
    out = []
    for m, a, _ in devs:
        mode = modes.get(m, "off")                    # 没报告过的是旧客户端，收不到
        whole = key(areas.get(m, ["**"])) == "all"
        if mode == "off":
            continue
        # ----2026-12-21 06:27 操作员本人的话也能送到自己开了 own 的设备 PB-106-11s
        if a == account:                              # 本人的话：只给开了 own 的设备，不管频道；发出这条的设备不收
            if m in owns and m != machine:
                out.append(m)
            continue
        # ----2026-12-21 06:27 操作员本人的话也能送到自己开了 own 的设备 PB-106-11e
        if ch == "all":
            ok = mode in ("all", "global") or whole   # 没声明工作区的设备，工作区就是全局
        else:
            ok = mode in ("all", "area") and key(areas.get(m, ["**"])) == ch
        if ok:
            out.append(m)
    return out


def view(r, name) -> dict:
    n = len(json.loads(r["img"] or "[]"))
    text = r["text"] + (("\n" if r["text"] else "") + f"[图片 {n} 张，在大屏上看]" if n else "")
    return {"n": r["id"], "ch": r["ch"], "globs": json.loads(r["globs"]), "from": name, "text": text,
            "voice": bool(r["voice"]), "at": r["t"]}   # t、id 是协议保留字段


def post(store, region, account, ch, text, voice=False, now=None, img=None, machine=None) -> dict:
    now = time.time() if now is None else now
    db = store._t(region)
    if db is None or not account or not store.can_access(account, region):
        return {"ok": False, "error": "not_member"}
    if store.self_host(region)["effective"]:
        return {"ok": False, "error": "self_host"}
    text = clean(text)
    img = image.check(store, region, img or [])
    if img is None:
        return {"ok": False, "error": "bad_image"}
    if not text and not img:
        return {"ok": False, "error": "empty"}
    if len(text) > MAX_TEXT:
        return {"ok": False, "error": "too_long", "limit": MAX_TEXT}
    devs, areas = _devices(store, region), _areas(store, region)
    if ch == "area" and machine:                      # PBS-44-11：设备发言默认发到自己的工作区
        ch = key(areas.get(machine, ["**"]))
    elif isinstance(ch, list):
        ch = key([str(x) for x in ch])
    chans = channels(store, region, devs, areas)
    c = next((x for x in chans if x["ch"] == ch), None)
    if c is None:
        return {"ok": False, "error": "bad_channel", "channels": [x["globs"] for x in chans]}
    if db.execute("SELECT COUNT(*) FROM chat WHERE region=? AND account=? AND t>?", (region, account, now - 60)).fetchone()[0] >= RATE:
        return {"ok": False, "error": "rate"}
    dst = targets(store, region, ch, account, devs, areas, machine)
    cur = db.execute("INSERT INTO chat(region, ch, globs, account, text, voice, t, dst, img) VALUES (?,?,?,?,?,?,?,?,?)",
                     (region, ch, json.dumps(c["globs"], ensure_ascii=False), account, text, int(bool(voice)), now, json.dumps(dst),
                      json.dumps(img) if img else None))
    image.touch(store, region, img, now)
    r = db.execute("SELECT * FROM chat WHERE id=?", (cur.lastrowid,)).fetchone()
    mine = [m for m, a, _ in devs if m in dst and a == account]
    return {"ok": True, "id": r["id"], "dst": dst, "mine": mine, "to": len({a for m, a, _ in devs if m in dst and a != account}),
            "msg": view(r, _name(store, account, devs))}


def sync(store, region, machine, mode, after, now=None, own=False) -> dict:
    """设备报告接收选项和收到哪里；返回该补送的消息（PBS-44-3）。"""
    now = time.time() if now is None else now
    if mode not in MODES:
        return {"ok": False, "error": "bad_mode"}
    db = store._t(region)
    own = 1 if own is True else 0
    cur = db.execute("SELECT mode, t, own FROM chat_mode WHERE region=? AND machine=?", (region, machine)).fetchone()
    off = store.db.execute("SELECT at FROM p2p_state WHERE org=? AND machine=? AND server_off=1", (store._org_of(region), machine)).fetchone()
    if cur is None or cur["mode"] != mode or cur["own"] != own or (off and off["at"] > cur["t"]):   # 没变就不写库，免得每次重连都让大屏重新生成快照
        db.execute("INSERT OR REPLACE INTO chat_mode(region, machine, mode, t, own) VALUES (?,?,?,?,?)", (region, machine, mode, now, own))
    last = db.execute("SELECT COALESCE(MAX(id),0) FROM chat WHERE region=?", (region,)).fetchone()[0]
    missed = []
    if mode != "off" and isinstance(after, int) and 0 <= after < last:
        devs = _devices(store, region)
        for r in db.execute("SELECT * FROM chat WHERE region=? AND id>? AND t>? ORDER BY id", (region, after, now - CATCH_UP)):
            if machine in json.loads(r["dst"]):
                me = next((a for m, a, _ in devs if m == machine), None)
                missed.append(dict(view(r, _name(store, r["account"], devs)), **({"mine": True} if me and me == r["account"] else {})))
    return {"ok": True, "last": last, "missed": missed}


def got(store, region, machine, ids, now=None) -> None:
    db = store._t(region)
    for i in [x for x in ids if isinstance(x, int)][:100] if isinstance(ids, list) else []:
        r = db.execute("SELECT dst FROM chat WHERE region=? AND id=?", (region, i)).fetchone()
        if r and machine in json.loads(r["dst"]):
            db.execute("INSERT OR IGNORE INTO chat_got VALUES (?,?,?)", (i, machine, time.time() if now is None else now))


def snapshot(store, region, tag, now=None) -> dict:
    """大屏用：频道列表和每个频道最近的消息。tag 是账号的不可逆标记函数。"""
    now = time.time() if now is None else now
    db, devs, areas = store._t(region), _devices(store, region), _areas(store, region)
    acct = {m: a for m, a, _ in devs}
    chans, msgs = channels(store, region, devs, areas), {}
    names = {}
    name = lambda a: names.setdefault(a, _name(store, a, devs))
    for c in chans:
        rows = db.execute("SELECT * FROM chat WHERE region=? AND ch=? AND t>? ORDER BY id DESC LIMIT ?",
                          (region, c["ch"], now - KEEP, SHOW)).fetchall()
        out = []
        for r in reversed(rows):
            # 已经退出或吊销的设备不再算人数
            to = {acct[m] for m in json.loads(r["dst"]) if m in acct}
            ok = {acct[g["machine"]] for g in db.execute("SELECT machine FROM chat_got WHERE id=?", (r["id"],)) if g["machine"] in acct}
            out.append({"id": r["id"], "a": tag(r["account"]), "n": name(r["account"]), "text": r["text"], "voice": bool(r["voice"]),
                        "img": image.info(store, region, json.loads(r["img"] or "[]")),
                        "t": r["t"], "got": len(ok & to), "to": len(to)})
        if out:
            msgs[c["ch"]] = out
        seen = list(dict.fromkeys(acct[m] for m in c["who"]))
        c["who"] = [{"a": tag(a), "n": name(a)} for a in seen]
    return {"channels": chans, "msgs": msgs}


def purge(store, now=None) -> None:
    now = time.time() if now is None else now
    for org in [r["org_id"] for r in store.db.execute("SELECT org_id FROM teams").fetchall()]:
        t = store._team_by_org(org)
        if t is None:
            continue
        if t.execute("SELECT 1 FROM chat WHERE t<=? LIMIT 1", (now - KEEP,)).fetchone():
            t.execute("DELETE FROM chat WHERE t<=?", (now - KEEP,))
            t.execute("DELETE FROM chat_got WHERE id NOT IN (SELECT id FROM chat)")
        image.sweep(store, org, t, now)


def forget(store, account) -> None:
    """注销账号时删掉这个人说过的话和传的图。"""
    for t in store._all_teams():
        t.execute("DELETE FROM chat WHERE account=?", (account,))
        t.execute("DELETE FROM board_rest WHERE account=?", (account,))                              # PBS-57-5
        t.execute("UPDATE board_tasks SET poster_acct=NULL WHERE poster_acct=?", (account,))
    image.forget(store, account)
