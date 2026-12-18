# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""影子链与发件箱（PBL-4、PBL-5、PBL-6）：把一个窗口的步做成签名批并提交到 refs/pb/<区域>/<机器>/wip。"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from pbcore import cbor, objects as O, privacy

from . import stepcap
from .gitlayer import EMPTY_TREE, Git, GitError, decode_message, encode_message


@dataclass
class Entry:
    commit: str
    mseq: int
    meta_b: bytes
    sig: bytes
    steps: list
    patch: bytes | None
    bid: bytes = b""
    meta: dict = field(default_factory=dict)

    @classmethod
    def from_commit(cls, git: Git, cid: str) -> "Entry":
        body, _, _ = git.commit_body(cid)
        d = decode_message(body)
        meta = cbor.loads(d["meta"])
        return cls(cid, meta["mseq"], d["meta"], d["sig"], d["steps"], d["patch"], O.bundle_id(d["meta"]), meta)


class Chain:
    def __init__(self, git: Git, region: str, machine: str, priv):
        self.git = git
        self.region = region
        self.machine = machine
        self.priv = priv
        self.index = git.shadow_index(region, machine)
        self.wip_ref = git.wip_ref(region, machine)
        self.acked_ref = git.acked_ref(region, machine)
        git.shadow_init(self.index)
        self.tip = git.rev(self.wip_ref)
        if self.tip:
            e = Entry.from_commit(git, self.tip)
            self.mseq, self.prev = e.mseq, e.bid
            _, _, tree = git.commit_body(self.tip)
            self.tree = tree
        else:
            self.mseq, self.prev = 0, O.ZERO32
            self.tree = git.shadow_write_tree(self.index)
        self.snap = stepcap.Snapshot(git, self.tree)
        self.staged: list = []  # 尚未写入影子 index 的条目

    # ------------------------------------------------------------ 发件箱

    def outbox(self) -> list:
        if not self.tip:
            return []
        acked = self.git.rev(self.acked_ref)
        ids = self.git.rev_list(self.tip, exclude=acked)
        return [Entry.from_commit(self.git, c) for c in ids]

    def entries_from(self, mseq: int) -> list:
        """从 mseq 开始的所有批（含已确认的），用于服务器要求补发更早的批（PBG-30-1）。"""
        if not self.tip:
            return []
        out = []
        for c in reversed(self.git.rev_list(self.tip)):
            e = Entry.from_commit(self.git, c)
            if e.mseq < mseq:
                break
            out.append(e)
        return list(reversed(out))

    def mark_acked(self, commit: str) -> None:
        self.git.update_ref(self.acked_ref, commit)

    # ------------------------------------------------------------ 攒批

    def stage(self, entries: list) -> None:
        self.staged.extend(entries)

    def build(self, steps: list, base_seq: int, scan_exclude=None, patch: bytes | None = None,
              undeclared_lane_seq: int = 0):
        """把步做成一批写入影子链。steps 是规范编码的步。scan_exclude 不为 None 时先做全量扫描。

        返回 (Entry, 额外生成的未声明步或 None)。没有任何步时返回 (None, None)。
        """
        self.git.shadow_update(self.index, self.staged)
        self.staged = []
        tree = self.git.shadow_write_tree(self.index)
        extra = None
        if scan_exclude is not None:
            # ----2026-12-18 11:25 排除表可以是函数，在 git 线程里扫描前一刻再取 PBL-7s
            if callable(scan_exclude):
                scan_exclude = scan_exclude()
            # ----2026-12-18 11:25 排除表可以是函数，在 git 线程里扫描前一刻再取 PBL-7e
            self.git.shadow_add_all(self.index, scan_exclude)
            t2 = self.git.shadow_write_tree(self.index)
            if t2 != tree:
                files = stepcap.undeclared_files(self.git, tree, t2, self.snap)
                if files:
                    extra = O.encode_step(stepcap.make_step("edit", "未声明改动", files,
                                                            lane_seq=undeclared_lane_seq,
                                                            t=int(time.time() * 1000)))
                    steps = list(steps) + [extra]
                tree = t2
        if not steps:
            self.tree = tree
            return None, None
        mseq = self.mseq + 1
        meta = O.make_bundle(region=self.region, machine=self.machine, mseq=mseq, prev=self.prev,
                             base_seq=base_seq, t_client=int(time.time() * 1000),
                             step_ids=[O.step_id(s) for s in steps], wip=tree,
                             patch_ref=O.sha256(patch) if patch else b"")
        mb = O.encode_bundle(meta)
        bid = O.bundle_id(mb)
        sig = O.sign(self.priv, bid)
        msg = encode_message(self.region, self.machine, mseq, mb, sig, steps, patch)
        cid = self.git.commit_tree(tree, self.tip, msg)
        self.git.update_ref(self.wip_ref, cid, self.tip or "")
        self.tip, self.mseq, self.prev, self.tree = cid, mseq, bid, tree
        self.snap.base_tree = tree
        return Entry(cid, mseq, mb, sig, list(steps), patch, bid, meta), extra

    def rewind(self, mseq: int) -> list:
        """把 wip 退回到 mseq 之前（限流退回，PBL-5）。返回被拆掉的批的步（按原顺序）。

        只能用于服务器从未收下过的批。影子 index 不回退：它本来就是最新内容。
        """
        if not self.tip or mseq > self.mseq:
            return []
        acked = self.git.rev(self.acked_ref)
        removed = [e for e in self.outbox() if e.mseq >= mseq]
        if not removed or removed[0].mseq != mseq or (acked and any(e.commit == acked for e in removed)):
            raise GitError("refusing to rewind acked bundles")
        first = removed[0]
        _, parents, _ = self.git.commit_body(first.commit)
        parent = parents[0] if parents else None
        if parent:
            self.git.update_ref(self.wip_ref, parent, self.tip)
            pe = Entry.from_commit(self.git, parent)
            self.mseq, self.prev = pe.mseq, pe.bid
        else:
            self.git.delete_ref(self.wip_ref)
            self.mseq, self.prev = 0, O.ZERO32
        self.tip = parent
        steps = []
        for e in removed:
            steps.extend(e.steps)
        return steps

    # ------------------------------------------------------------ 真实提交挂接（PBL-6）

    def follow_head(self, old: str | None, new: str | None):
        """PBG-33-1：HEAD 被外部 git 操作移动（切分支、pull、rebase、reset、stash pop）后，
        把影子 index 里两次 HEAD 之间变了、且工作区已经和新 HEAD 一致的文件对齐到新 HEAD，
        这些变化不算本人的编辑；工作区里另外的改动照常在下次扫描时算步。返回 git_op 元信息或 None。"""
        if not new or new == old:
            return None
        gd = self.git.git_dir
        flags = {n: os.path.exists(os.path.join(gd, n)) for n in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD")}
        flags["rebase"] = flags.pop("REBASE_HEAD") or os.path.isdir(os.path.join(gd, "rebase-merge")) or os.path.isdir(os.path.join(gd, "rebase-apply"))
        if old and self.git.is_ancestor(old, new):
            kind = "ff"
        elif old and self.git.is_ancestor(new, old):
            kind = "back"
        elif old:
            kind = "rewrite" if flags["rebase"] else "switch"
        else:
            kind = "init"
        rc, br = self.git.run_rc("symbolic-ref", "-q", "--short", "HEAD")
        info = {"op": kind, "old": (old or "")[:40], "new": new[:40], "branch": br.decode().strip()[:80] if rc == 0 else ""}
        if flags["MERGE_HEAD"]:
            info["merge"] = True
        if kind == "rewrite" or (kind == "switch" and old and not self.git.is_ancestor(old, new)):
            info["rewritten"] = kind == "rewrite"          # PBG-33-10：非快进，大屏记一条 force push / 改写事件
        if not old:
            return info
        try:
            diffs = self.git.diff_trees(old + "^{tree}", new + "^{tree}")
        except GitError:
            return info
        entries = []
        for d in diffs:
            p = d["path"]
            full = os.path.join(self.git.top, *p.split("/"))
            if d["new"]:
                if os.path.isfile(full) and not os.path.islink(full):
                    try:
                        same = self.git.hash_file(p) == d["new"]
                    except GitError:
                        same = False
                elif d["new_mode"] in ("120000", "160000"):
                    same = True
                else:
                    same = False
                if same:
                    entries.append((d["new_mode"], d["new"], p))
                    self.snap.set(p, (d["new_mode"], d["new"]))
            elif not os.path.exists(full):
                entries.append(("0", None, p))
                self.snap.set(p, None)
        self.git.shadow_update(self.index, entries)
        info["aligned"] = str(len(entries))
        return info

    def link_commits(self, last_head, last_link_mseq: int) -> tuple:
        """返回 (新的 HEAD, [git.link 消息], 新的 last_link_mseq)。"""
        head = self.git.head()
        if not head or head == last_head:
            return last_head, [], last_link_mseq
        links = []
        commits = self.git.new_commits(last_head, head)
        lo, hi = last_link_mseq + 1, self.mseq
        for c in commits:
            rng = f"{lo}..{hi}" if hi >= lo else "-"
            self.git.notes_add(c, f"pb {self.region} {self.machine} mseq {rng}")
            info = self.git.commit_info(c)
            info["author"] = privacy.scrub_text(info["author"], 100); info["subject"] = privacy.scrub_text(info.get("subject", ""), 120)
            info.update(mseq_from=lo if hi >= lo else 0, mseq_to=hi if hi >= lo else 0)
            links.append(info)
            lo = hi + 1
        return head, links, max(last_link_mseq, hi)


def empty_tree() -> str:
    return EMPTY_TREE
