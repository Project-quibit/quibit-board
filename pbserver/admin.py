# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""管理命令（PBV-13）：设备登记、区域、成员、吊销。设备码流程的替身。"""

from __future__ import annotations

import json
import time

from pbcore import proto

from .store import Store
from . import ghapp, member


# PBS-47-2：主页能让协作板做的全部操作；吊销、删除、导出、备份、发兑换码不在内，只能在服务器本机的命令行做
WEB_OPS = (
    "team-create", "invite", "join", "teams", "pair", "enroll",
    "link", "leave", "gh-bind", "profile", "role", "preferences",
    "avatar", "nick", "accept", "mode", "kick", "redeem",
    "premium", "contribute", "plan", "identity-start", "identity-poll",
)


def run(args) -> int:
    st = Store(args.db, proto.server_config(None))
    try:
        if args.cmd == "storage":
            from pathlib import Path
            root=Path(args.directory).resolve(strict=True)
            if not (root/"HEAD").is_file() or not (root/"objects").is_dir():
                raise ValueError("expected bare repository")
            size=sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and f.resolve()==f)
            print(json.dumps(member.transact(st.db,member.storage,st.db,args.org,size,args.settle)))
        elif args.cmd == "thesis":                     # KT-5-5：学术板超额结算，默认只预览
            from . import thesis
            print(json.dumps(thesis.bill_all(st, args.settle), ensure_ascii=False, indent=1))
        elif args.cmd == "issue-code":
            print(member.issue(st.db,args.points,args.days))
        elif args.cmd == "enroll":
            mid = st.enroll(bytes.fromhex(args.pubkey), args.account, args.name)
            print(mid)
        elif args.cmd == "region-create":
            st.region_create(args.region, args.org, args.tier)
            print(f"region {args.region} ({args.tier})")
        elif args.cmd == "member-add":
            st.member_add(args.org, args.account)
            print(f"{args.account} -> {args.org}")
        elif args.cmd == "revoke":
            st.revoke(args.machine)
            print(f"revoked {args.machine}")
        elif args.cmd == "backup":                     # PBG-33-12：每天由计划任务调用
            print("\n".join(st.backup(args.out, args.keep)))
        elif args.cmd == "sandboxes":                  # PBS-39-4：每个板沙箱的占用
            import json as _j
            print(_j.dumps(st.sandboxes(), ensure_ascii=False, indent=1))
        elif args.cmd == "fsck":                       # PBG-33-13
            bad = st.fsck()
            print("\n".join(bad) or "ok")
            return 1 if bad else 0
        elif args.cmd == "account-delete":             # PBG-33-14
            print(f"{st.account_delete(args.account)} devices")
        elif args.cmd == "export":
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(st.team_export(args.org), f, ensure_ascii=False)
            print(args.out)
        elif args.cmd == "web":                        # WEB-45：只供主页进程在本机调用，输出 JSON
            return _web(st, args)
        elif args.cmd == "show":
            reg = st.region(args.region)
            if not reg:
                print("no such region")
                return 1
            n = st.bundle_count(args.region)
            print(f"region {reg['id']} tier={reg['tier']} epoch={reg['epoch']} head={reg['head_seq']} bundles={n}")
            for lv in st.leases_list(args.region, time.time()):
                print(f"  lease {lv['target']} {lv['mode']} by {lv['holder']} ({lv['expires_in']}s)")
        return 0
    finally:
        st.close()


def _web(st, args) -> int:
    out = web_call(st, args.op, args.account, args.arg, args.name)
    print(json.dumps(out, ensure_ascii=True))
    return 0 if "error" not in out else 1


def web_call(st, op: str, account: str, arg: str = "", name: str = "") -> dict:   # PBS-45：命令行和 /local/web 共用
    if op not in WEB_OPS:
        return {"error": "op"}
    import types
    from .store import StoreError
    args = types.SimpleNamespace(op=op, account=account, arg=arg, name=name)
    try:
        if args.op in ("identity-start","identity-poll"):
            out = ghapp.identity(st.db,args.account,args.op=="identity-start")
            if out.get("login"):
                ghapp.refresh_due(st.db,args.account)
        elif args.op in ("profile","role","preferences","avatar","nick","accept","mode","kick","redeem","premium","contribute","plan"):
            out = member.transact(st.db,member.action,st,args.account,args.op,args.arg,args.name)
        elif args.op == "team-create":
            out = st.team_create(args.account, args.arg, args.name or "collab")
        elif args.op == "invite":
            out = st.invite_create(args.arg, args.account)
        elif args.op == "join":
            out = st.invite_redeem(args.account, args.arg)
            if out is None:
                out = {"error": "invalid"}
        elif args.op == "gh-bind":                    # PBS-26-5：--arg state，--name 安装 ID
            if not args.name.isdigit():
                raise StoreError("bad installation")
            ln = st.link_by_state(args.arg, args.account)
            try:
                if ln["kind"] == "any":   # WEB-50-1
                    info = ghapp.discover(int(args.name))
                else:
                    info = ghapp.verify(int(args.name), ln["kind"], ln["name"])
            except ghapp.GhError as e:
                raise StoreError(str(e)) from None
            if ln["kind"] == "any":
                out = st.link_bind_many(ln["org"], info["targets"], int(args.name), info["account"], args.account)
            else:
                out = st.link_bind(ln["org"], ln["kind"], ln["name"], int(args.name), info["account"], args.account)
            ghapp.refresh_due(st.db,args.account)
        elif args.op == "leave":                      # WEB-48：--arg 团队 ID
            out = st.team_leave(args.arg, args.account)
        elif args.op == "link":                       # PBS-26：--arg 团队 ID，--name repo:owner/name 或 org:name
            kind, _, name = args.name.partition(":")
            # ----2026-12-20 21:50 非成员也能让服务器去外站查仓库：先核成员再外查 BH-84s
            if not st.is_member(args.arg, args.account):
                raise StoreError("not a member")
            # ----2026-12-20 21:50 非成员也能让服务器去外站查仓库：先核成员再外查 BH-84e
            if kind == "pub":                         # PB-83：先在库外核对公开仓，再记账
                from . import pubrepo
                try:
                    info = pubrepo.check(name)
                except pubrepo.PubRepoError as e:
                    raise StoreError(f"public repo: {e}")
                out = st.team_link_pub(args.arg, args.account, info)
            else:
                out = st.team_link(args.arg, args.account, kind, name)
        elif args.op == "teams":
            out = {"teams": st.teams_of(args.account)}
        elif args.op == "pair":
            out=member.transact(st.db,st.pair,args.account,args.arg,args.name)
        elif args.op == "enroll":
            out = {"machine": st.enroll_web(bytes.fromhex(args.arg), args.account, args.name)}
        else:
            out = {"error": "op"}
    except (StoreError, ValueError, ghapp.GhError) as e:
        out = {"error": str(e)}
    return out


def add_parser(sub):
    p = sub.add_parser("admin", help="管理命令")
    p.add_argument("--db", required=True)
    s2 = p.add_subparsers(dest="cmd", required=True)
    e = s2.add_parser("enroll")
    e.add_argument("pubkey")
    e.add_argument("--account", required=True)
    e.add_argument("--name", required=True)
    r = s2.add_parser("region-create")
    r.add_argument("region")
    r.add_argument("--org", required=True)
    r.add_argument("--tier", default="free")
    m = s2.add_parser("member-add")
    m.add_argument("org")
    m.add_argument("account")
    v = s2.add_parser("revoke")
    v.add_argument("machine")
    b = s2.add_parser("backup")
    b.add_argument("out")
    b.add_argument("--keep", type=int, default=14)
    s2.add_parser("fsck")
    s2.add_parser("sandboxes")
    ad = s2.add_parser("account-delete")
    ad.add_argument("account")
    ex = s2.add_parser("export")
    ex.add_argument("org")
    ex.add_argument("out")
    storage=s2.add_parser("storage")
    storage.add_argument("org")
    storage.add_argument("directory")
    storage.add_argument("--settle",action="store_true")
    s2.add_parser("thesis").add_argument("--settle", action="store_true")
    issue = s2.add_parser("issue-code")
    issue.add_argument("points",type=int)
    issue.add_argument("--days",type=int,default=30)
    wb = s2.add_parser("web")
    wb.add_argument("op", choices=WEB_OPS)
    wb.add_argument("--account", required=True)
    wb.add_argument("--arg", default="")
    wb.add_argument("--name", default="")
    w = s2.add_parser("show")
    w.add_argument("region")
    p.set_defaults(func=run)
