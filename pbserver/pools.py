# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-76. Per-team accounting and shared limits, persisted across restarts."""

import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from . import member

SYD = ZoneInfo("Australia/Sydney")
SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_pool(
 period TEXT,window INTEGER,org TEXT,regular REAL,vip REAL, PRIMARY KEY(period,window,org));
"""


def advance(db, region, amount=0, now=None, limits=None):
    now = time.time() if now is None else now
    org = db.execute("SELECT org_id FROM region_index WHERE id=?", (region,)).fetchone()
    if not org:
        return 0
    org = org[0]
    people = member.members(db, org)
    ratio = sum(
        r["role"] in ("premium", "admin") or (r["premium"] or 0) > now for r in people
    ) / max(1, len(people))
    d = datetime.fromtimestamp(now, SYD).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    end = d.replace(year=d.year + int(d.month == 12), month=d.month % 12 + 1)
    if limits is None:
        cfg = {}
        if os.getenv("RD_GATE_CFG"):
            try:
                with open(os.environ["RD_GATE_CFG"], encoding="utf8") as f:
                    cfg = json.load(f)
            except (ValueError, OSError):
                pass
        rate = min(
            float(cfg.get("abuse_mbps", 50)), float(cfg.get("uplink_mbps") or 1e12)
        )
        limits = {
            "month": float(cfg.get("abuse_month_gb", 1000)) * 1e9,
            "speed": rate * 1e6 * 10 / 8,
        }
        if cfg.get("abuse_bytes"):
            limits["hour"] = float(cfg["abuse_bytes"])
    rd = {}
    if os.getenv("RD_STATE"):
        try:
            with open(os.environ["RD_STATE"], encoding="utf8") as f:
                rd = json.load(f).get("pools", {})
        except (ValueError, OSError):
            pass
    until = 0
    for period, cap in limits.items():
        window = 10 if period == "speed" else 3600
        start, stop = (
            (int(d.timestamp()), int(end.timestamp()))
            if period == "month"
            else (int(now // window) * window, (int(now // window) + 1) * window)
        )
        if amount:
            db.execute(
                "DELETE FROM usage_pool WHERE period=? AND window<?", (period, start)
            )
            db.execute(
                """INSERT INTO usage_pool VALUES(?,?,?,?,?) ON CONFLICT(period,window,org)
                DO UPDATE SET regular=regular+excluded.regular,vip=vip+excluded.vip""",
                (period, start, org, amount * (1 - ratio), amount * ratio),
            )
        reg, vip = db.execute(
            "SELECT sum(regular),sum(vip) FROM usage_pool WHERE period=? AND window=?",
            (period, start),
        ).fetchone()
        key = d.strftime("%Y-%m") if period == "month" else int(now // window)
        share = rd.get(period)
        if share and share[0] == key:
            reg, vip = (reg or 0) + share[1], (vip or 0) + share[2]
        if (ratio <= 0.5 and (reg or 0) >= cap * 0.7 * 0.4) or (
            ratio >= 0.5 and (vip or 0) >= cap * 0.7 * 0.6
        ):
            until = max(until, stop)
    return until
