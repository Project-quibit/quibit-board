# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-70/71/75. Local authority; web actions never accept a caller-supplied identity."""

import calendar
import hashlib
import json
import secrets
import time
from datetime import datetime, timezone

from pbcore.thesis import RATE, UNIT, prepaid

SCHEMA = """
CREATE TABLE IF NOT EXISTS hosting_credit(org TEXT PRIMARY KEY,bytes INTEGER,credit INTEGER,at REAL);
CREATE TABLE IF NOT EXISTS profiles(
 account TEXT PRIMARY KEY, lang TEXT, hue INTEGER, style INTEGER DEFAULT 0, accepted TEXT,
 github INTEGER UNIQUE, login TEXT, qualified INTEGER DEFAULT 0, balance INTEGER DEFAULT 0,
 premium REAL DEFAULT 0, role TEXT DEFAULT 'member');
CREATE TABLE IF NOT EXISTS policy(
 org TEXT PRIMARY KEY, mode TEXT DEFAULT 'site', manual TEXT DEFAULT '[]', owners TEXT DEFAULT '[]',
 checked REAL DEFAULT 0, fund INTEGER DEFAULT 0, plan TEXT, expiry REAL DEFAULT 0, renewed REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS vouchers(hash TEXT PRIMARY KEY, value INTEGER, expires REAL);
CREATE TABLE IF NOT EXISTS journal(account TEXT,org TEXT,kind TEXT,amount INTEGER,balance INTEGER,at REAL);
CREATE TABLE IF NOT EXISTS kicks(org TEXT,account TEXT,hash TEXT,until REAL, PRIMARY KEY(org,account,hash));
CREATE TABLE IF NOT EXISTS p2p_state(org TEXT, machine TEXT, server_off INTEGER, at REAL, xpub BLOB, xsig BLOB, PRIMARY KEY(org, machine));
CREATE TABLE IF NOT EXISTS device_login(account TEXT PRIMARY KEY, code TEXT, until REAL, next REAL, delay INTEGER);
"""
PRICES = {"week": 1000, "month": 3000}


def month(t, delta=1):
    d = datetime.fromtimestamp(t, timezone.utc)
    y, m = divmod(d.year * 12 + d.month - 1 + delta, 12)
    return d.replace(
        year=y, month=m + 1, day=min(d.day, calendar.monthrange(y, m + 1)[1])
    ).timestamp()


def issue(db, value, days):
    if not 1 <= value <= 100000000 or not 1 <= days <= 3650:
        raise ValueError("range")
    code = "".join(
        secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(16)
    )
    db.execute(
        "INSERT INTO vouchers VALUES(?,?,?)",
        (digest(code), value, time.time() + days * 86400),
    )
    return code


def digest(s):
    return hashlib.sha256(s.strip().upper().encode()).hexdigest()


def policy(db, org):
    if not db.execute("SELECT 1 FROM policy WHERE org=?", (org,)).fetchone():
        db.execute("INSERT OR IGNORE INTO policy(org) VALUES(?)", (org,))
    return db.execute("SELECT * FROM policy WHERE org=?", (org,)).fetchone()


def p2p_report(db, org, machine, off, now, xpub=None, xsig=None):
    """PB-99-7：设备报告是否关闭与服务器数据交换（只含开关状态和它签过名的密钥交换公钥）。报告过的设备全关时记下时刻。"""
    old = db.execute("SELECT xpub, xsig FROM p2p_state WHERE org=? AND machine=?", (org, machine)).fetchone()
    if xpub is None and old:
        xpub, xsig = old[0], old[1]
    db.execute("INSERT OR REPLACE INTO p2p_state VALUES(?,?,?,?,?,?)", (org, machine, 1 if off else 0, now, xpub, xsig))
    policy(db, org)
    rows = db.execute("SELECT server_off FROM p2p_state WHERE org=?", (org,)).fetchall()
    all_off = bool(rows) and all(r[0] for r in rows)
    cur = db.execute("SELECT all_off_at FROM policy WHERE org=?", (org,)).fetchone()[0] or 0
    db.execute("UPDATE policy SET all_off_at=? WHERE org=?", ((cur or now) if all_off else 0, org))


def p2p_data(db, org):
    """PB-99-7：服务器又收到数据批，说明有人开着，撤销「全员关闭」。"""
    db.execute("UPDATE policy SET all_off_at=0 WHERE org=? AND all_off_at>0", (org,))


def self_host_state(db, org):
    p = policy(db, org)
    locked = p["mode"] == "self_host"
    return {"locked": locked, "effective": locked or bool(p["all_off_at"])}


def members(db, org):
    return db.execute(
        """SELECT m.account_id a,p.github,p.login,p.role,p.premium,p.nick FROM org_members m
        LEFT JOIN profiles p ON p.account=m.account_id WHERE m.org_id=?""",
        (org,),
    ).fetchall()


def named(db, account):
    r = db.execute("SELECT nick FROM profiles WHERE account=?", (account,)).fetchone()
    return bool(r and r["nick"])


def show_name(db, account, device=""):
    """PBS-55：给别人看的名字：自己取的名字；没取就给代号，不露设备名、邮箱和 GitHub 登录名。"""
    r = db.execute("SELECT nick FROM profiles WHERE account=?", (account,)).fetchone()
    if r and r["nick"]:
        return r["nick"]
    if account in ("member", "gone") or account.startswith("deleted:"):   # 主持本机的库收到的本来就是名字；已注销的写着「已注销成员」
        return device or "已离开的成员"
    return "成员 " + hashlib.sha256(("pb-acct:" + account.strip().lower()).encode()).hexdigest()[:4]


def managers(db, org):
    ids = json.loads(policy(db, org)["owners"])
    owners = {r["a"] for r in members(db, org) if r["github"] in ids}
    creator = db.execute(
        "SELECT owner FROM team_meta WHERE org_id=?", (org,)
    ).fetchone()
    return owners or ({creator[0]} if creator else set())


def view(db, org, account):
    p = policy(db, org)
    admin = account in managers(db, org)
    people = members(db, org)
    return dict(
        admin=admin,
        mode=p["mode"],
        fund=p["fund"],
        expiry=p["expiry"],
        plan=p["plan"],
        exempt=any(r["role"] == "admin" for r in people),
        people=[
            dict(id=digest(r["a"]), name=show_name(db, r["a"]))
            for r in people
            if r["a"] != account
        ]
        if admin
        else [],
    )


LOOK_STYLES = 8   # 与账户面板的样式数一致（WEB-51）


def ensure_look(db, a):
    """PB-85：账号第一次出现时随机给一个初始形象；已经有形象的不动。"""
    import secrets
    hue, style = secrets.randbelow(360), secrets.randbelow(LOOK_STYLES)
    db.execute("INSERT OR IGNORE INTO profiles(account,hue,style) VALUES(?,?,?)", (a, hue, style))
    db.execute("UPDATE profiles SET hue=?,style=? WHERE account=? AND hue IS NULL", (hue, style, a))


def profile(db, a):
    ensure_look(db, a)
    out = dict(
        db.execute(
            "SELECT lang,hue,style,accepted,login,balance,premium,qualified,avatar,nick FROM profiles WHERE account=?",
            (a,),
        ).fetchone()
    )
    out["avatar"] = json.loads(out["avatar"]) if out.get("avatar") else None
    return out


# ----2026-12-19 03:05 个人形象的自定义只存在本页，没有保存到服务器 PBE-39s
_BIO, _TECH, _ACC = ("flagella", "arc", "fork", "thorn"), ("shell", "bracket", "diamond", "rod", "fin"), ("antenna", "halo", "crown", "orbit", "tail")


NICK_MAX = 20
NICK_RESERVED = ("逑比德", "quibit", "管理员", "官方")   # 含有就拒绝


def clean_nick(text):
    """WEB-63：账号名字。空串返回 None（恢复默认）。"""
    import unicodedata
    t = unicodedata.normalize("NFKC", text)
    if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp") for c in t):
        raise ValueError("nick")
    t = " ".join(t.split())
    if not t:
        return None
    low = "".join(t.lower().split())
    if len(t) > NICK_MAX or "@" in t or any(w in low for w in NICK_RESERVED) or low in ("admin", "administrator") or not any(c.isalnum() for c in t):
        raise ValueError("nick")
    return t


def clean_avatar(obj):
    """PBE-39：只留形象需要的字段，类型和范围都检查；不合格抛 ValueError。"""
    def num(x, lo, hi):
        if type(x) not in (int, float) or not lo <= x <= hi:
            raise ValueError("avatar")
        return round(float(x), 3)
    if not isinstance(obj, dict):
        raise ValueError("avatar")
    hue, rot, sym = obj.get("hue"), obj.get("rot", 0), obj.get("sym")
    if type(hue) is not int or hue not in range(360) or type(rot) is not int or rot not in range(6):
        raise ValueError("avatar")
    if not isinstance(sym, list) or len(sym) != 6 or any(not isinstance(x, str) or len(x) > 4 for x in sym):
        raise ValueError("avatar")
    bio, tech, acc = obj.get("bio") or [], obj.get("tech") or [], obj.get("acc") or []
    if not all(isinstance(v, list) for v in (bio, tech, acc)) or len(bio) > 4 or len(tech) > 4 or len(acc) > 5:
        raise ValueError("avatar")
    out = {"seed": str(obj.get("seed", ""))[:80], "hue": hue, "rot": rot, "sym": sym, "bio": [], "tech": [], "acc": []}
    for p in bio:
        if not isinstance(p, dict) or p.get("kind") not in _BIO:
            raise ValueError("avatar")
        out["bio"].append({"kind": p["kind"], "at": num(p.get("at"), 0, 1), "len": num(p.get("len"), 0, 20),
                           "bend": num(p.get("bend"), -5, 5), "ph": num(p.get("ph"), 0, 7)})
    for p in tech:
        if not isinstance(p, dict) or p.get("kind") not in _TECH:
            raise ValueError("avatar")
        out["tech"].append({"kind": p["kind"], "at": num(p.get("at"), 0, 1), "len": num(p.get("len"), 0, 20)})
    for p in acc:
        if not isinstance(p, dict) or p.get("kind") not in _ACC or any(x["kind"] == p["kind"] for x in out["acc"]):
            raise ValueError("avatar")
        out["acc"].append({"kind": p["kind"]})
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode()) > 2048:
        raise ValueError("avatar")
    return out, text
# ----2026-12-19 03:05 个人形象的自定义只存在本页 PBE-39e


def transact(db, fn, *args):
    db.execute("BEGIN IMMEDIATE")
    try:
        r = fn(*args)
        db.commit()
        return r
    except Exception:
        db.rollback()
        raise


def log(db, a, org, kind, n, balance):
    db.execute(
        "INSERT INTO journal VALUES(?,?,?,?,?,?)",
        (a, org, kind, n, balance, time.time()),
    )


def purchase(db, org, plan, a, renew=False):
    p = policy(db, org)
    now = time.time()
    if any(r["role"] == "admin" for r in members(db, org)):
        return
    if renew and p["plan"] != plan:
        return
    if plan not in PRICES or p["fund"] < PRICES[plan]:
        raise ValueError("insufficient funds")
    if renew and (p["expiry"] <= now or p["expiry"] > now + 86400 or p["plan"] != plan):
        return
    start = max(now, p["expiry"])
    end = month(start) if plan == "month" else start + 604800
    db.execute(
        "UPDATE policy SET expiry=?,plan=?,fund=fund-? WHERE org=?",
        (end, plan, PRICES[plan], org),
    )
    log(db, a, org, "renew" if renew else plan, -PRICES[plan], p["fund"] - PRICES[plan])


def tier(db, org, default):
    p = db.execute("SELECT * FROM policy WHERE org=?", (org,)).fetchone()
    if any(r["role"] == "admin" for r in members(db, org)):
        return "paid"
    if p and p["plan"]:
        if (
            time.time() < p["expiry"] <= time.time() + 86400
            and p["fund"] >= PRICES[p["plan"]]
            and not db.in_transaction
        ):
            transact(db, purchase, db, org, p["plan"], "system", True)
        return "paid" if p["expiry"] > time.time() else default
    return default


def action(st, a, op, org="", value=""):
    db = st.db
    user = profile(db, a)
    now = time.time()
    if op == "preferences":
        obj = json.loads(value)
        if (
            not isinstance(obj, dict)
            or type(obj.get("hue")) is not int
            or type(obj.get("style")) is not int
            or obj.get("lang") not in ("zh", "en")
            or obj.get("hue") not in range(360)
            or obj.get("style") not in range(8)
        ):
            raise ValueError("preferences")
        db.execute(
            "UPDATE profiles SET lang=?,hue=?,style=? WHERE account=?",
            (obj["lang"], obj["hue"], obj["style"], a),
        )
    elif op == "avatar":                                      # PBE-39
        cfg, text = clean_avatar(json.loads(value))
        db.execute("UPDATE profiles SET avatar=?,hue=? WHERE account=?", (text, cfg["hue"], a))
    elif op == "nick":                                        # WEB-63
        db.execute("UPDATE profiles SET nick=? WHERE account=?", (clean_nick(value), a))
    elif op == "accept":
        db.execute("UPDATE profiles SET accepted=? WHERE account=?", (value, a))
    elif op == "role":
        if value not in ("member", "premium", "admin"):
            raise ValueError("role")
        db.execute("UPDATE profiles SET role=? WHERE account=?", (value, a))
    elif op == "redeem":
        row = db.execute(
            "DELETE FROM vouchers WHERE hash=? AND expires>? RETURNING value",
            (digest(value), now),
        ).fetchone()
        if not row:
            raise ValueError("invalid code")
        n = row[0]
        db.execute("UPDATE profiles SET balance=balance+? WHERE account=?", (n, a))
        log(db, a, None, op, n, user["balance"] + n)
    elif op == "premium":
        if user["balance"] < 990:
            raise ValueError("insufficient funds")
        db.execute(
            "UPDATE profiles SET balance=balance-990,premium=? WHERE account=?",
            (month(max(now, user["premium"])), a),
        )
        log(db, a, None, op, -990, user["balance"] - 990)
    elif op != "profile":
        if not st.is_member(org, a):
            raise ValueError("not a member")
        p = policy(db, org)
        if op == "contribute":
            n = int(value)
            if n <= 0 or user["balance"] - n < (-500 if user["qualified"] else 0):
                raise ValueError("insufficient funds")
            db.execute("UPDATE profiles SET balance=balance-? WHERE account=?", (n, a))
            db.execute("UPDATE policy SET fund=fund+? WHERE org=?", (n, org))
            log(db, a, org, "debit", -n, user["balance"] - n)
            log(db, a, org, op, n, p["fund"] + n)
        elif op == "plan":
            purchase(db, org, value, a)
        elif a not in managers(db, org):
            raise ValueError("admin only")
        elif op == "mode":
            if value not in ("site", "github", "manual", "self_host"):   # PB-100、PB-99-6
                raise ValueError("bad mode")
            db.execute("UPDATE policy SET mode=? WHERE org=?", (value, org))
        elif op == "kick":
            target = next(
                (r["a"] for r in members(db, org) if digest(r["a"]) == value), None
            )
            if not target or target == a:
                raise ValueError("bad target")
            st.team_leave(org, target)
            db.execute(
                """INSERT OR REPLACE INTO kicks SELECT org_id,account_id,code_hash,?
             FROM member_left WHERE org_id=? AND account_id=?""",
                (now + 86400, org, target),
            )
            db.execute(
                "DELETE FROM member_left WHERE org_id=? AND account_id=?", (org, target)
            )
        else:
            raise ValueError("bad operation")
    return profile(db, a)


def storage(db, org, size, settle=False, now=None):
    """PB-78：代码托管按 1 GB·月购买，用完才再收；默认只预览。两次执行之间按上次记下的大小消耗。"""
    now = time.time() if now is None else now
    if (
        not db.execute("SELECT 1 FROM team_meta WHERE org_id=?", (org,)).fetchone()
        or size < 0
    ):
        raise ValueError("invalid team or size")
    old = db.execute("SELECT bytes,credit,at FROM hosting_credit WHERE org=?", (org,)).fetchone()
    credit = max(0, old[1] - old[0] * max(0, int(now - old[2]))) if old else 0
    points, days = (0, credit // size // 86400) if credit and size else prepaid(size)
    if any(r["role"] == "admin" for r in members(db, org)):
        points, days = 0, None
    if settle:
        if points:
            fund = policy(db, org)["fund"]
            if fund < points:
                raise ValueError("insufficient funds")
            db.execute("UPDATE policy SET fund=fund-? WHERE org=?", (points, org))
            log(db, "system", org, "storage", -points, fund - points)
        db.execute(
            "INSERT OR REPLACE INTO hosting_credit VALUES(?,?,?,?)",
            (org, size, credit + points // RATE * UNIT, now),
        )
    return dict(settled=settle, bytes=size, points=points, days=days)
