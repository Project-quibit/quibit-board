# -*- coding: utf-8 -*-
"""
立体视图里每条命题链朝哪个方向伸。卡片离中心的远近仍由距离决定，这里只给方向（单位向量）。
球面：同组相聚、有跨命题关系的靠近、其余互相排开；扇形：每组占一段水平角，仰角不超过约 30 度。
"""
import math
import numpy as np
unit = lambda v: v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def relax(U, G, lk, sep, it, fan=None, cap=.52):
    same = np.array([[a == b != "X" for b in G] for a in G]); Ga = np.array(G)
    for t in range(it):
        D = np.clip(U @ U.T, -1, 1); A = np.arccos(D); np.fill_diagonal(A, 9)
        T = unit(U[None] - D[..., None] * U[:, None]); w = np.where(A < sep, (A - sep) / sep * 3, -.02 / A**2) + .05 * (same + lk) * np.minimum(A, 1.5); np.fill_diagonal(w, 0)
        U = unit(U + (.03 * (1 - t / it) + .002) * np.clip((w[..., None] * T).sum(1), -3, 3))
        if fan:
            el, az = np.clip(np.arcsin(np.clip(U[:, 2], -1, 1)), -cap, cap), np.arctan2(U[:, 1], U[:, 0])
            for g, (c, h) in fan.items(): m = Ga == g; az[m] = c + np.clip((az[m] - c + math.pi) % (2 * math.pi) - math.pi, -h, h)
            U = np.c_[np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)]
    return U


def directions(chains, edges, angles):
    """chains: 命题链编号；edges: 有跨命题关系的 (链, 链)；angles: 链 → 平铺图里的角度（度，向下为正）。"""
    G = [c[0] for c in chains]; n = len(chains); ix = {c: i for i, c in enumerate(chains)}; lk = np.zeros((n, n))
    for a, b in edges: lk[ix[a], ix[b]] = lk[ix[b], ix[a]] = 1
    a0 = np.radians([-angles[c] for c in chains]); gs = [g for g in dict.fromkeys(G) if g != "X"]; best = None
    for sd in range(4):          # 换几个起点，取最不挤、关系又最近的一个
        r = np.random.default_rng(sd); cen = {g: unit(r.normal(size=3)) for g in gs}
        U = relax(unit(np.array([cen.get(g, np.zeros(3)) + r.normal(size=3) * .3 for g in G])), G, lk, .40, 1200); A = np.arccos(np.clip(U @ U.T, -1, 1)); np.fill_diagonal(A, 9)
        q = A.min() - (.25 * float((A * lk).sum() / lk.sum()) if lk.any() else 0)
        if best is None or q > best[0]: best = (q, U)
    mid = {g: np.angle(np.mean([np.exp(1j * a0[i]) for i in range(n) if G[i] == g])) for g in gs}; w = {g: G.count(g)**.5 for g in gs}; fan, a = {}, -math.pi
    for g in sorted(gs, key=mid.get): h = math.pi * w[g] / sum(w.values()); fan[g] = (a + h, h * .86); a += 2 * h
    r = np.random.default_rng(1); el = np.array([(i % 3 - 1) * .35 + r.normal() * .05 for i in range(n)]); az = np.array([fan[G[i]][0] + r.normal() * fan[G[i]][1] * .5 if G[i] in fan else a0[i] for i in range(n)])
    F = relax(np.c_[np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)], G, lk, .3, 1200, fan)
    return {k: {c: [round(float(x), 4) for x in V[ix[c]]] for c in chains} for k, V in (("sphere", best[1]), ("fan", F))}
