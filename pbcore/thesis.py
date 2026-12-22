# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""开题板（KT）客户端和服务器共用的规则：收哪些文件、容量和价格。"""

from __future__ import annotations

import re

VIEW = "board/_view.json"                       # 从 研究白板.html 里取出的显示数据
FREE = 99_000_000                               # 每个团队免费的字节数（KT-5）
RATE = 32                                       # 超出部分：积分 / GB·月，同代码仓（PB-23）
MAX_FILE, MAX_VIEW, MAX_FILES = 99_000_000, 8 * 1024 * 1024, 400
MONTH = 30 * 86400
UNIT = 10 ** 9 * MONTH                          # 付一份 RATE 买到的存储量：1 GB·月，没用满的顺延
KEEP = 10                                       # 每板保留几个版本
CHUNK = 512 * 1024
SHA = re.compile(r"[0-9a-f]{64}")
_NAME = r'[^\\/:*?"<>|\x00-\x1f\x7f.\s][^\\/:*?"<>|\x00-\x1f\x7f]{0,119}'
_ALLOWED = re.compile(r"board/(config|propositions|counts|citations|_view)\.json|literature/(papers|edges)\.tsv"
                      rf"|results/{_NAME}\.(tsv|csv)|方案/{_NAME}\.(md|sha256)")
_DEVICE = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.I)


def allowed(path) -> bool:
    """只收白名单里的文件；顺带挡住越出目录和 Windows 设备名。"""
    return isinstance(path, str) and bool(_ALLOWED.fullmatch(path)) and not _DEVICE.match(path.split("/")[-1])


def manifest(files) -> dict:
    """核对清单 [[路径, 哈希, 字节数]…]，返回 {路径: (哈希, 字节数)}；不合规抛 ValueError。"""
    if not isinstance(files, (list, tuple)) or not 0 < len(files) <= MAX_FILES:
        raise ValueError("bad_files")
    out, seen, sizes = {}, set(), {}
    for x in files:
        if not isinstance(x, (list, tuple)) or len(x) != 3:
            raise ValueError("bad_files")
        p, h, n = x
        if not allowed(p) or p.lower() in seen or not isinstance(h, str) or not SHA.fullmatch(h):
            raise ValueError("bad_files")
        if type(n) is not int or not 0 <= n <= (MAX_VIEW if p == VIEW else MAX_FILE):
            raise ValueError("too_big")
        if sizes.setdefault(h, n) != n:
            raise ValueError("bad_files")
        seen.add(p.lower())
        out[p] = (h, n)
    if not {VIEW, "board/config.json", "board/propositions.json"} <= set(out):
        raise ValueError("incomplete")
    return out


def prepaid(size: int, credit: int = 0) -> tuple:
    """存 size 字节要补多少积分才够 30 天、补完能管多少天。credit 是还没用完的存储量（字节·秒）。开题板和代码托管共用。"""
    if size <= 0:
        return 0, None
    units = max(0, -(-(size * MONTH - credit) // UNIT))
    return units * RATE, (credit + units * UNIT) // size // 86400


def charge(used: int, credit: int = 0) -> tuple:
    """开题板：只收超出免费额度的部分；没超时天数为 None。"""
    return prepaid(used - FREE, credit)
