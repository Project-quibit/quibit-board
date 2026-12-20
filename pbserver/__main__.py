# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""服务端入口：`python -m pbserver serve|admin ...`。"""

from __future__ import annotations

import argparse
import json
import sys

from . import admin


def serve(args) -> int:
    import uvicorn

    from pbcore import proto

    from .app import create_app

    cfg = None
    if args.config:
        with open(args.config, encoding="utf-8") as f:
            cfg = json.load(f)
    app = create_app(args.db, cfg, args.key, args.link_token)
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level, ws="websockets",
                ws_max_size=proto.MAX_MESSAGE + 65536, ws_ping_interval=None, lifespan="on")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pbserver")
    sub = ap.add_subparsers(dest="top", required=True)
    s = sub.add_parser("serve", help="启动协调服务")
    s.add_argument("--db", required=True)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--config")
    s.add_argument("--key")
    s.add_argument("--link-token", help="主页与协作板之间的令牌文件（PBS-45）")
    s.add_argument("--log-level", default="warning")
    s.set_defaults(func=serve)
    admin.add_parser(sub)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
