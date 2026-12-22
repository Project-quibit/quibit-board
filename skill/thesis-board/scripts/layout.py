# -*- coding: utf-8 -*-
"""
按距离向外伸展的排版。每条命题链是一条臂，卡片离参考文献区边界的远近 = 与参考论文的距离（见 build_board.py）。
横向统一拉伸 1.68 倍，所以等距线画成椭圆；臂的长度只由距离决定，外形因此不规则。
文献卡都在中央参考文献区内（距离 0）。分项结果贴着所属命题，只表示归属，不单独表示距离。
"""
import math
import numpy as np
KX = 1.68; HWMAX = 13          # 单臂最大半角（度）；命题少时多出的角度留作臂间空隙
def scarcity(n, ref=400):
    """文献稀缺度：0 篇为 1，ref 篇以上为 0。"""
    return max(0, min(1, 1 - math.log(1 + n) / math.log(1 + ref)))
def distances(ids, counts, steps, ref=400):
    """每张主卡的距离 0–10 与文献篇数。steps: 卡 → 推理步数；counts: 链 → {topic, method, aspect} 篇数。
    距离 = 10 × (0.4 × 推理步数/8 + 0.6 × 稀缺度)；同一条链后一张至少远 0.4。"""
    F, NP = {}, {}; sc = lambda n: scarcity(n, ref)
    for ch, ss in ids.items():
        c = counts[ch]; last = 0
        for s in "LIMSH":
            k = ch + s
            if s not in ss: continue
            if s == "L": F[k], NP[k] = 0, None; continue
            q = {"I": sc(c["topic"]), "M": sc(c["method"]), "S": sc(c["method"]), "H": .35 * sc(c["method"]) + .65 * sc(c["aspect"])}[s]
            F[k] = last = round(min(10, max(last + .4, 4 * steps[k] / 8 + 6 * q)), 1); NP[k] = c[{"I": "topic", "H": "aspect"}.get(s, "method")]
    return F, NP
def sequence(order, chains, proj):
    """臂的先后次序：同组相邻；跨组命题放在两个来源组之间，不相邻时放在第一来源组之后。"""
    n = len(order); host = {}
    for x, (a, b) in proj.items(): i, j = order.index(a[0]), order.index(b[0]); host[x] = j if (j + 1) % n == i and (i + 1) % n != j else i
    seq = []
    for i, g in enumerate(order):
        seq += [c for c in chains if c[0] == g] + ["|"]
        for x in proj:
            if host[x] == i: seq += [x, "|"]
    return seq
def solve(views, far, chains, proj, parent, s, r0, order, iters=70):
    """views: [(节点表, 宽, 高, 项目卡宽, 项目卡高, 间隙)]。返回每个视图的坐标，或 None。"""
    seq = sequence(order, chains, proj)
    R = lambda k: r0 + s * far[k]; arms = [c for c in seq if c != "|"]; assert len(arms) == len(chains) + len(proj), "有臂未排入"
    leaves = [{c: [] for c in arms} for _ in views]
    for v, (N, *_) in enumerate(views):
        for k in N:
            if k[0] == "R": leaves[v][parent[k][:-1]].append(k)
    W = {c: 1 + .02 * max(len(l[c]) for l in leaves) for c in arms}; best = None
    for it in range(iters):
        gap = 1.6; tot = 360 - gap * seq.count("|"); q = sum(W.values()); a = -152.0; cen = {}
        wd = {c: min(tot * W[c] / q, 2 * HWMAX) for c in arms}; pad = (tot - sum(wd.values())) / len(arms)
        for c in seq:
            if c == "|": a += gap; continue
            cen[c] = (a + (pad + wd[c]) / 2, wd[c] / 2); a += wd[c] + pad
        fail, res = {}, []
        for v, (N, cw, chh, xw, xh, g) in enumerate(views):
            P, B = {}, np.zeros((0, 4))                       # B: 已放卡片（归一化坐标）
            dim = lambda k: ((xw if k[0] == "X" else cw) + g) / KX
            hei = lambda k: (xh if k[0] == "X" else chh) + g
            def clear(xy, w, h, b):          # 候选点中不与 b 重叠的
                return ~((abs(xy[:, :1] - b[None, :, 0]) < (b[None, :, 2] + w) / 2 - .5) & (abs(xy[:, 1:2] - b[None, :, 1]) < (b[None, :, 3] + h) / 2 - .5)).any(1)
            main = sorted([c + t for c in arms for t in "IMSHU" if c + t in N], key=lambda k: far[k])
            for k in main:
                c = k[:-1]; ce, hw = cen[c]; r = R(k); u = np.arange(0, hw * 1.02 + .01, .25)
                th = np.radians(ce + np.stack([u, -u], 1).ravel()); rr = np.array([r + x * s for x in (0, .08, -.08, .16, -.16)])
                xy = np.concatenate([np.stack([q * np.cos(th), q * np.sin(th)], 1) for q in rr]); f = clear(xy, dim(k), hei(k), B)
                if not f.any(): fail[c] = fail.get(c, 0) + 1; continue
                x, y = xy[np.argmax(f)]; P[k] = (float(x), float(y)); B = np.vstack([B, [x, y, dim(k), hei(k)]])
            for c in arms:
                ls = leaves[v][c]
                if not ls: continue
                ce, hw = cen[c]; rs, rh = R(c + "S"), R(c + "H"); w, h = dim("R"), hei("R")
                ax, ay = P.get(c + "I", (R(c + "I") * math.cos(math.radians(ce)), R(c + "I") * math.sin(math.radians(ce))))
                cand = []
                for r in np.arange(r0 + h * .55, rh + h * .2, h / 7):
                    H = hw if r <= rs else max(math.degrees(w * .6 / r), hw * (1 - .8 * ((r - rs) / (rh - rs))**1.5)) if r < rh else math.degrees(w * .6 / r)
                    st = math.degrees(w / 7 / r); a_ = np.radians(ce + np.arange(-H, H + st, st)); cand.append(np.stack([r * np.cos(a_), r * np.sin(a_)], 1))
                xy = np.concatenate(cand); xy = xy[np.argsort(np.hypot(xy[:, 0] - ax, xy[:, 1] - ay), kind="stable")]
                xy = xy[clear(xy, w, h, B)]; n = 0
                while n < len(ls) and len(xy):
                    x, y = xy[0]; P[ls[n]] = (float(x), float(y)); n += 1; b = np.array([[x, y, w, h]]); B = np.vstack([B, b]); xy = xy[clear(xy, w, h, b)]
                if n < len(ls): fail[c] = fail.get(c, 0) + (len(ls) - n) * (.12 if v else .4)
            res.append(P)
        if not fail: return dict(P=res, cen=cen, seq=seq, it=it)
        if best is None or sum(fail.values()) < best[0]: best = (sum(fail.values()), dict(fail))
        if it >= 25 and best[0] > 5: break          # 差得太多，再调宽度也放不下
        for c, f in fail.items(): W[c] *= 1 + min(.35, .1 * f)
        for c in W:
            if c not in fail: W[c] = max(.35, W[c] * .985)
    print(f"  s={s} r0={r0} 放不下，最少缺 {best[0]:.1f}：", best[1]); return None
def ring(cards, cen, w, h, core, r_out, taken=()):
    """文献卡放进参考文献区：交错网格，避开中央标题，按所属臂的方向就近入座；taken 为已放好的卡片 (x, y, 宽, 高)，不与它们重叠。"""
    from scipy.optimize import linear_sum_assignment
    best = None
    for off in (0, .5):
        for sh in (0, .5):
            S = []
            for j in range(-12, 13):
                for i in range(-12, 13):
                    x, y = (i + ((j + 24) % 2) * .5 + sh) * w, (j + off) * h
                    if math.hypot(x, y) <= r_out and math.hypot(max(0, abs(x) - w / 2), max(0, abs(y) - h / 2)) >= core: S.append((x, y))
            S = [(x, y) for x, y in S if all(abs(x - a) >= (w + c) / 2 - .5 or abs(y - b) >= (h + d) / 2 - .5 for a, b, c, d in taken)]
            if len(S) < len(cards): continue
            C = np.array([[abs((cen[k[:-1]][0] - math.degrees(math.atan2(y, x)) + 180) % 360 - 180)**1.6 - math.hypot(x, y) * .02 for x, y in S] for k in cards]); i, j = linear_sum_assignment(C)
            if best is None or C[i, j].sum() < best[0]: best = (C[i, j].sum(), {cards[a]: S[b] for a, b in zip(i, j)})
    assert best, "参考文献区放不下"; return best[1]
