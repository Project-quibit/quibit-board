# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""机器链独占锁（PBA-8-10）：同一台机器、同一区域，同一时间只允许一个工作目录同步。

设备密钥在用户目录，影子链的 ref 在仓库共享的 refs/pb/ 下，所以同一仓库的两个 worktree
各起一个守护进程，会写同一条机器链，服务端会判成分叉并冻结（PBG-18-2）。
锁文件放在 git-common-dir 里，由操作系统的文件锁保证：进程崩溃后锁自动释放。
"""

from __future__ import annotations

import json
import os


class ChainBusy(SystemExit):
    pass


def _lock(f) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


class ChainLock:
    def __init__(self, common_dir: str, region: str, machine: str, worktree: str):
        d = os.path.join(common_dir, "pb", "chain-locks")
        os.makedirs(d, exist_ok=True)
        base = os.path.join(d, f"{region}-{machine}")
        self.lock_path, self.owner_path = base + ".lock", base + ".owner"
        self.worktree = os.path.normcase(os.path.normpath(worktree))
        self.f = open(self.lock_path, "a+b")
        if not _lock(self.f):
            self.f.close()
            self.f = None
            try:
                with open(self.owner_path, encoding="utf-8") as g:
                    other = json.load(g).get("worktree", "?")
            except (OSError, ValueError):
                other = "?"
            raise ChainBusy(
                f"区域 {region} 已由本机的另一个工作目录在同步：{other}。"
                "同一台机器、同一区域只能有一个工作目录同步（PBA-8-10）；请先停掉那边的守护进程（pb stop）。")
        with open(self.owner_path, "w", encoding="utf-8") as g:
            json.dump({"worktree": self.worktree, "pid": os.getpid()}, g, ensure_ascii=False)

    def release(self):
        if self.f:
            try:
                os.unlink(self.owner_path)
            except OSError:
                pass
            self.f.close()   # 关闭文件即释放系统锁
            self.f = None
