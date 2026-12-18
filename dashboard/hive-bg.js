// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// 协作板背景：取自主页 web/home/index.html 的三维蜂巢背景（WEB-22），脉冲改为淡银色（PB-38）
(function () {
'use strict';
const cv = $('hive'), cx = cv.getContext('2d');
let W, H, DPR, F, CY;
const CELL = 560, INSET = 0.24, FAR = 2000, NEAR = 30, SPEED = 34;   // 三维抖动网格：每格必有一个亮点，最小间距 = 2*INSET*CELL ≈ 270（世界单位）
const R = Math.ceil(FAR / CELL);
const cells = new Map(), waves = [];
const GOLD = '214,220,230'   /* 协作板版本：脉冲改为淡银色（PB-38） */, CYAN = '127,224,208';
function rng(seed) {
  return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}
const SEED = (Math.random() * 1e9) | 0;
const unit = (r) => { const z = r() * 2 - 1, a = r() * Math.PI * 2, s = Math.sqrt(1 - z * z); return [s * Math.cos(a), s * Math.sin(a), z]; };
function growHub(hub, r) {
  const N = hub.nodes, E = hub.edges;
  N.push({x: hub.x, y: hub.y, z: hub.z, d: 0, gold: 0});
  const branch = (from, dir, depth) => {
    if (depth > 5 || N.length > 46) return;
    const p = N[from], len = 34 + r() * 12;
    const j = unit(r); let dx = dir[0] + j[0] * 0.55, dy = dir[1] + j[1] * 0.55, dz = dir[2] + j[2] * 0.55;
    const m = Math.hypot(dx, dy, dz) || 1; dx /= m; dy /= m; dz /= m;
    const nx = p.x + dx * len, ny = p.y + dy * len, nz = p.z + dz * len;
    for (const o of N) if ((o.x - nx) ** 2 + (o.y - ny) ** 2 + (o.z - nz) ** 2 < 20 * 20) return;
    N.push({x: nx, y: ny, z: nz, d: depth, gold: 0});
    const me = N.length - 1; E.push([from, me]);
    const q = r(), forks = q < 0.24 ? 0 : q < 0.62 ? 1 : q < 0.86 ? 2 : 3;
    for (let f = 0; f < forks; f++) { const k = unit(r); branch(me, [dx + k[0] * 1.1, dy + k[1] * 1.1, dz + k[2] * 1.1], depth + 1); }
  };
  const roots = 3 + Math.floor(r() * 4);
  for (let k = 0; k < roots; k++) branch(0, unit(r), 1);
  for (let tries = 0; N.length < 14 && tries < 8; tries++) branch(Math.floor(r() * N.length), unit(r), 1);   // 太小就补长
}
function cellAt(i, j, k, now) {
  const key = i + ',' + j + ',' + k; let c = cells.get(key);
  if (c) return c;
  const r = rng((i * 73856093) ^ (j * 19349663) ^ (k * 83492791) ^ SEED);
  const P = (n) => (n + INSET + r() * (1 - 2 * INSET)) * CELL;
  const hub = {x: P(i), y: P(j), z: P(k), nodes: [], edges: [], born: now, period: 6 + r() * 6, next: now + 0.5 + r() * 6, last: -99};
  growHub(hub, r);
  const strays = [];
  for (let n = 0; n < 4; n++) strays.push({x: (i + r()) * CELL, y: (j + r()) * CELL, z: (k + r()) * CELL, gold: 0, a: 0.2 + r() * 0.25});
  c = {i, j, k, hub, strays}; cells.set(key, c); return c;
}
function size() {
  DPR = Math.min(devicePixelRatio || 1, 2);
  W = cv.clientWidth; H = cv.clientHeight; cv.width = W * DPR; cv.height = H * DPR;
  F = Math.max(W, H) * 0.9; CY = H * 0.42;
}
// 镜头：位置 + 正交基（前 f、右 r、上 u）；偏航为主、俯仰很小，不翻滚
// 滚动联动（WEB-22）：用户滚动 → 镜头沿上下方向平移 + 随速度轻微俯仰；切换子网址的回顶不计入
const scrl = {acc: 0, shown: 0, last: scrollY, tilt: 0};
addEventListener('scroll', () => {
  const d = scrollY - scrl.last; scrl.last = scrollY; scrl.acc += d;
  if (reduce) requestAnimationFrame(draw);
}, {passive: true});
function bgTop() { scrollTo({top: 0, behavior: 'instant'}); scrl.last = scrollY; }   // 回顶但不带动背景
const cam = {x: 0, y: 0, z: 0, yaw0: Math.random() * Math.PI * 2, f: [0, 0, 1], r: [1, 0, 0], u: [0, 1, 0]};
function orient(t) {
  const yw = cam.yaw0 + 0.7 * Math.sin(t * 0.029) + 0.4 * Math.sin(t * 0.017 + 1.3) + 0.25 * Math.sin(t * 0.053 + 0.4);
  const pt = 0.18 * Math.sin(t * 0.023 + 0.5) + 0.1 * Math.sin(t * 0.041 + 2) + scrl.tilt;
  const cp = Math.cos(pt), sp = Math.sin(pt), cyw = Math.cos(yw), syw = Math.sin(yw);
  const f = [cp * syw, sp, cp * cyw], r = [cyw, 0, -syw];
  cam.f = f; cam.r = r; cam.u = [f[1] * r[2] - f[2] * r[1], f[2] * r[0] - f[0] * r[2], f[0] * r[1] - f[1] * r[0]];
}
function proj(p) {   // 写入 p.sx, p.sy, p.s（每世界单位的像素数）, p.zc（深度）
  const dx = p.x - cam.x, dy = p.y - cam.y, dz = p.z - cam.z, f = cam.f, r = cam.r, u = cam.u;
  const zc = dx * f[0] + dy * f[1] + dz * f[2];
  p.zc = zc;
  if (zc < NEAR) return false;
  const s = F / zc;
  p.sx = W / 2 + (dx * r[0] + dy * r[1] + dz * r[2]) * s;
  p.sy = CY - (dx * u[0] + dy * u[1] + dz * u[2]) * s;
  p.s = s;
  return p.sx > -200 && p.sx < W + 200 && p.sy > -200 && p.sy < H + 200;
}
const fog = (zc) => zc < NEAR ? 0 : Math.min(1, (zc - NEAR) / 160) * Math.pow(Math.max(0, 1 - zc / FAR), 1.3);
function emit(x, y, z, str, max, micro) {
  if (micro && waves.length > 160) return;
  waves.push({x, y, z, r: 0, pr: 0, str, max, micro});
}
let bgLast = performance.now() / 1000; const T0 = bgLast;
function draw(nowMs) {
  const t = nowMs / 1000, dt = Math.min(0.05, t - bgLast); bgLast = t;
  const gap = scrl.acc - scrl.shown, step = reduce ? gap : gap * Math.min(1, dt * 7);
  scrl.shown += step;
  scrl.tilt = reduce ? 0 : Math.max(-0.12, Math.min(0.12, -gap * 0.0006));
  orient(reduce ? 0 : t - T0);
  if (step) { const k = step * 0.9; cam.x -= cam.u[0] * k; cam.y -= cam.u[1] * k; cam.z -= cam.u[2] * k; }
  if (!reduce) { cam.x += cam.f[0] * SPEED * dt; cam.y += cam.f[1] * SPEED * dt; cam.z += cam.f[2] * SPEED * dt; }
  // 取镜头周围的格子，只留在视锥附近的
  const ci = Math.floor(cam.x / CELL), cj = Math.floor(cam.y / CELL), ck = Math.floor(cam.z / CELL);
  const vis = [];
  for (let i = ci - R; i <= ci + R; i++) for (let j = cj - R; j <= cj + R; j++) for (let k = ck - R; k <= ck + R; k++) {
    const mx = (i + 0.5) * CELL - cam.x, my = (j + 0.5) * CELL - cam.y, mz = (k + 0.5) * CELL - cam.z;
    const zc = mx * cam.f[0] + my * cam.f[1] + mz * cam.f[2];
    if (zc < -CELL || zc > FAR + CELL) continue;
    const lim = (zc + CELL) * Math.max(W, H) / F * 0.7 + CELL;
    if (Math.abs(mx * cam.r[0] + my * cam.r[1] + mz * cam.r[2]) > lim || Math.abs(mx * cam.u[0] + my * cam.u[1] + mz * cam.u[2]) > lim) continue;
    vis.push(cellAt(i, j, k, t));
  }
  if (cells.size > 1600) for (const [key, c] of cells)
    if (Math.abs(c.i - ci) > R + 1 || Math.abs(c.j - cj) > R + 1 || Math.abs(c.k - ck) > R + 1) cells.delete(key);
  const hubs = vis.map(c => c.hub);
  // 周期金脉冲与球面接力（三维距离）
  if (!reduce) for (const h of hubs) if (t > h.next) { emit(h.x, h.y, h.z, 1, 640, false); h.next = t + h.period; h.last = t; }
  for (const w of waves) {
    w.pr = w.r; w.r += (w.micro ? 26 : 80) * dt;
    if (w.micro) continue;
    const hit = (p) => { const d = Math.hypot(p.x - w.x, p.y - w.y, p.z - w.z); return d > w.pr && d <= w.r ? d : 0; };
    for (const h of hubs) {
      if (Math.abs(h.x - w.x) > w.r + 60 || Math.abs(h.y - w.y) > w.r + 60 || Math.abs(h.z - w.z) > w.r + 60) continue;
      const dh = hit(h);
      if (dh > 1 && t - h.last > 3 && w.str * 0.62 > 0.2) { h.last = t; h.next = Math.max(h.next, t + h.period * 0.5); emit(h.x, h.y, h.z, w.str * 0.62, 640, false); }
      for (let n = 1; n < h.nodes.length; n++) { const nd = h.nodes[n]; if (hit(nd)) { nd.gold = Math.max(nd.gold, w.str); emit(nd.x, nd.y, nd.z, w.str * 0.7, 20, true); } }
    }
    for (const c of vis) for (const sd of c.strays) if (hit(sd)) sd.gold = Math.max(sd.gold, w.str * 0.8);
  }
  for (let k = waves.length - 1; k >= 0; k--) if (waves[k].r >= waves[k].max) waves.splice(k, 1);

  cx.setTransform(DPR, 0, 0, DPR, 0, 0);
  cx.clearRect(0, 0, W, H);
  // 由远及近绘制
  for (const h of hubs) { const dx = h.x - cam.x, dy = h.y - cam.y, dz = h.z - cam.z; h.zc = dx * cam.f[0] + dy * cam.f[1] + dz * cam.f[2]; }
  hubs.sort((a, b) => b.zc - a.zc);
  const decay = Math.pow(0.25, dt);
  // 线和普通节点按透明度分档，各档一次性描画（批量绘制，减少绘制调用）
  const EL = 12, NL = 12, eb = Array.from({length: EL}, () => []), nb = Array.from({length: NL}, () => []), golds = [];
  for (const h of hubs) {
    if (h.zc < -200 || h.zc > FAR + 200) continue;
    const fade = Math.min(1, (t - h.born) / 2.5);
    for (const nd of h.nodes) proj(nd);
    for (const [a, b] of h.edges) {
      const p = h.nodes[a], q = h.nodes[b];
      if (p.zc < NEAR || q.zc < NEAR) continue;
      const al = Math.max(0.2 - q.d * 0.025, 0.05) * fade * fog((p.zc + q.zc) / 2);
      if (al < 0.008) continue;
      eb[Math.min(EL - 1, Math.floor(al / 0.2 * EL))].push(p.sx, p.sy, q.sx, q.sy);
    }
    for (let n = 1; n < h.nodes.length; n++) {
      const nd = h.nodes[n], g = nd.gold; nd.gold = g * decay;
      if (nd.zc < NEAR) continue;
      const fg = fog(nd.zc) * fade; if (fg < 0.015) continue;
      const rad = Math.min(3.5, Math.max(0.6, (1.1 + g) * nd.s));
      if (g > 0.04) golds.push(nd.sx, nd.sy, rad, (0.25 + g * 0.5) * fg);
      else nb[Math.min(NL - 1, Math.floor(Math.max(0.65 - nd.d * 0.08, 0.12) * fg / 0.65 * NL))].push(nd.sx, nd.sy, rad);
    }
  }
  cx.lineWidth = 1;
  for (let l = 0; l < EL; l++) {
    const e = eb[l]; if (!e.length) continue;
    cx.strokeStyle = `rgba(160,158,176,${((l + 0.5) / EL * 0.2).toFixed(3)})`; cx.beginPath();
    for (let k = 0; k < e.length; k += 4) { cx.moveTo(e[k], e[k + 1]); cx.lineTo(e[k + 2], e[k + 3]); }
    cx.stroke();
  }
  for (let l = 0; l < NL; l++) {
    const e = nb[l]; if (!e.length) continue;
    cx.fillStyle = `rgba(210,206,222,${((l + 0.5) / NL * 0.65).toFixed(3)})`; cx.beginPath();
    for (let k = 0; k < e.length; k += 3) { cx.moveTo(e[k] + e[k + 2], e[k + 1]); cx.arc(e[k], e[k + 1], e[k + 2], 0, Math.PI * 2); }
    cx.fill();
  }
  for (let k = 0; k < golds.length; k += 4) {
    cx.fillStyle = `rgba(${GOLD},${golds[k + 3]})`; cx.beginPath(); cx.arc(golds[k], golds[k + 1], golds[k + 2], 0, Math.PI * 2); cx.fill();
  }
  // 亮点光晕由远及近
  for (const h of hubs) {
    const c0 = h.nodes[0];
    if (h.zc < NEAR || h.zc > FAR) continue;
    if (c0.sx === undefined || c0.zc < NEAR) continue;
    const fade = Math.min(1, (t - h.born) / 2.5), fg = fog(c0.zc) * fade; if (fg < 0.015) continue;
    const br = 1 + (reduce ? 0 : Math.sin(t * 2 + h.x) * 0.2), gr0 = Math.min(90, 30 * br * c0.s);
    const gr = cx.createRadialGradient(c0.sx, c0.sy, 0, c0.sx, c0.sy, gr0);
    gr.addColorStop(0, `rgba(${CYAN},${0.45 * fg})`); gr.addColorStop(1, `rgba(${CYAN},0)`);
    cx.fillStyle = gr; cx.beginPath(); cx.arc(c0.sx, c0.sy, gr0, 0, Math.PI * 2); cx.fill();
    cx.fillStyle = `rgba(223,251,246,${fg})`; cx.beginPath(); cx.arc(c0.sx, c0.sy, Math.min(6, Math.max(0.8, 2.6 * c0.s)), 0, Math.PI * 2); cx.fill();
  }
  for (const c of vis) {
    const fade = Math.min(1, (t - c.hub.born) / 2.5);
    for (const sd of c.strays) {
      const g = sd.gold; sd.gold = g * decay;
      if (!proj(sd)) continue;
      const fg = fog(sd.zc) * fade; if (fg < 0.01) continue;
      cx.fillStyle = g > 0.04 ? `rgba(${GOLD},${(0.2 + g * 0.45) * fg})` : `rgba(200,196,214,${sd.a * fg})`;
      cx.beginPath(); cx.arc(sd.sx, sd.sy, Math.min(2.5, Math.max(0.5, (0.9 + g * 0.8) * sd.s)), 0, Math.PI * 2); cx.fill();
    }
  }
  // 金色球面脉冲（投影为圆环，极淡）
  for (const w of waves) {
    if (!proj(w) && w.zc < NEAR) continue;
    const life = 1 - w.r / w.max, fg = fog(w.zc), rr = w.r * w.s;
    if (rr < 0.5 || fg < 0.01) continue;
    if (!w.micro) {
      cx.strokeStyle = `rgba(${GOLD},${0.05 * w.str * life * fg})`; cx.lineWidth = Math.max(2, 10 * w.s);
      cx.beginPath(); cx.arc(w.sx, w.sy, rr, 0, Math.PI * 2); cx.stroke();
    }
    cx.strokeStyle = `rgba(${GOLD},${(w.micro ? 0.22 : 0.13) * w.str * life * fg})`; cx.lineWidth = 1;
    cx.beginPath(); cx.arc(w.sx, w.sy, rr, 0, Math.PI * 2); cx.stroke();
  }
  if (!reduce) requestAnimationFrame(draw);
}
size();
{ orient(0); bgLast = performance.now() / 1000; }
requestAnimationFrame(draw);
addEventListener('resize', () => { size(); if (reduce) requestAnimationFrame(draw); });
})();
