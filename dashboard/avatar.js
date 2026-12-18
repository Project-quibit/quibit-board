// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// 逑比德协作板成员形象生成器（PB-30）
// 核心不变：六边形两半 + 眼睛 + 瞳孔，与站点标志（WEB-21）同源。
// 可变：生物侧（右上）触须、弧刺、钩刺；科技侧（左下）拆件外壳、阶梯支架、菱角、断续杆；
// 六条外框边外各可悬浮一个符号（任意字符，用 textContent 写入，不解析 HTML）；外框可按 60° 一格旋转，符号跟着边走、字保持正立。
(function (root) {
  'use strict';
  const SVGNS = 'http://www.w3.org/2000/svg';
  const NX = 0.5, NY = -0.866;            // 斜缝法线，指向生物侧
  const CORE = {
    bio:  'M20.4 23.7 32 17 45 24.5V38',
    tech: 'M43.6 40.3 32 47 19 39.5V26',
    eye:  'M32 20.5C37.8 25.5 37.8 38.5 32 43.5 26.2 38.5 26.2 25.5 32 20.5Z',
    pupil:'M32 28.8V35.2',
    lid:  'M26.6 31.4C29.2 35.2 34.8 35.2 37.4 31.4'
  };
  // 外缘锚点所在的边：起点、终点、外法线
  const EDGES = {
    bio: [
      [[22.5, 22.5], [32, 17], [-0.5, -0.866]],
      [[32, 17], [45, 24.5], [0.5, -0.866]],
      [[45, 24.5], [45, 37], [1, 0]]
    ],
    tech: [
      [[19, 27], [19, 39.5], [-1, 0]],
      [[19, 39.5], [32, 47], [-0.5, 0.866]],
      [[32, 47], [42.5, 41], [0.5, 0.866]]
    ]
  };
  const BIO_KINDS = ['flagella', 'arc', 'fork', 'thorn'];
  const TECH_KINDS = ['shell', 'bracket', 'diamond', 'rod', 'fin'];
  const ACC_KINDS = ['antenna', 'halo', 'crown', 'orbit', 'tail'];
  const EDGE_NAMES = ['右上', '右', '右下', '左下', '左', '左上'];   // 未旋转时六条边的位置

  // ---- 确定性随机：同一个种子永远得到同一个形象 ----
  function hash(s) { let h = 2166136261; for (const c of String(s)) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
  function rng(seed) { let a = hash(seed); return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  const pick = (r, arr) => arr[Math.floor(r() * arr.length)];
  const f = (n) => Math.round(n * 100) / 100;

  // 由种子生成一份可编辑的配置；用户可以覆盖任意字段
  function makeConfig(seed, over) {
    const r = rng(seed);
    const nb = 1 + Math.floor(r() * 4), nt = 1 + Math.floor(r() * 4);
    const bio = [], tech = [];
    for (let i = 0; i < nb; i++) bio.push({ kind: pick(r, BIO_KINDS), at: (i + 0.5 + (r() - 0.5) * 0.5) / nb, len: 5 + r() * 5, bend: (r() - 0.5) * 2.4, ph: r() * 6 });
    for (let i = 0; i < nt; i++) tech.push({ kind: pick(r, TECH_KINDS), at: (i + 0.5 + (r() - 0.5) * 0.5) / nt, len: 3 + r() * 4 });
    const cfg = { seed: String(seed), hue: Math.floor(r() * 360), rot: 0, sym: ['', '', '', '', '', ''], bio, tech, acc: [] };
    return Object.assign(cfg, over || {});
  }

  function anchor(side, at) {                     // at ∈ [0,1) 沿该侧三条边连续取点
    const E = EDGES[side], u = Math.min(0.999, Math.max(0, at)) * E.length, k = Math.floor(u), t = u - k;
    const [[x0, y0], [x1, y1], [nx, ny]] = E[k];
    return { x: x0 + (x1 - x0) * t, y: y0 + (y1 - y0) * t, nx, ny, tx: (x1 - x0), ty: (y1 - y0) };
  }
  function el(tag, attrs, parent) { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }

  function wave(a, len, bend, amp, ph, t) {        // 触须：沿长度传播的波，末端摆幅大
    const pts = [];
    for (let j = 0; j <= 8; j++) {
      const u = j / 8, along = len * u;
      const lat = bend * u * u * 2 + amp * Math.pow(u, 1.5) * Math.sin(u * 5.2 - t * 2.2 + ph);
      pts.push([a.x + a.nx * 1.4 + a.nx * along - a.ny * lat, a.y + a.ny * 1.4 + a.ny * along + a.nx * lat]);
    }
    let d = `M${f(pts[0][0])} ${f(pts[0][1])}`;
    for (let j = 1; j < pts.length - 1; j++) { const mx = (pts[j][0] + pts[j + 1][0]) / 2, my = (pts[j][1] + pts[j + 1][1]) / 2; d += `Q${f(pts[j][0])} ${f(pts[j][1])} ${f(mx)} ${f(my)}`; }
    const e = pts[pts.length - 1]; d += `L${f(e[0])} ${f(e[1])}`;
    return { d, end: e, pre: pts[pts.length - 2] };
  }

  function drawBio(g, p, t, amp) {
    const a = anchor('bio', p.at);
    if (p.kind === 'flagella' || p.kind === 'fork') {
      const w = wave(a, p.len, p.bend, amp, p.ph, t);
      el('path', { d: w.d, class: 'o' }, g);
      if (p.kind === 'flagella') el('circle', { cx: f(w.end[0]), cy: f(w.end[1]), r: 0.9, class: 'o' }, g);
      else { const dx = w.end[0] - w.pre[0], dy = w.end[1] - w.pre[1], L = Math.hypot(dx, dy) || 1, ux = dx / L, uy = dy / L;
        el('path', { d: `M${f(w.end[0])} ${f(w.end[1])}l${f((ux - uy) * 2)} ${f((uy + ux) * 2)}M${f(w.end[0])} ${f(w.end[1])}l${f((ux + uy) * 2)} ${f((uy - ux) * 2)}`, class: 'o' }, g); }
    } else if (p.kind === 'arc') {                 // 弧刺
      const sx = a.x + a.nx * 1.4, sy = a.y + a.ny * 1.4, ex = sx + a.nx * p.len, ey = sy + a.ny * p.len, c = p.bend * 2;
      el('path', { d: `M${f(sx)} ${f(sy)}Q${f((sx + ex) / 2 - a.ny * c)} ${f((sy + ey) / 2 + a.nx * c)} ${f(ex)} ${f(ey)}`, class: 'o' }, g);
    } else {                                       // 钩刺
      const sx = a.x + a.nx * 1.4, sy = a.y + a.ny * 1.4, l = Math.min(p.len, 4);
      el('path', { d: `M${f(sx)} ${f(sy)}l${f(a.nx * l - a.ny * 1.4)} ${f(a.ny * l + a.nx * 1.4)}l${f(a.ny * 1.6)} ${f(-a.nx * 1.6)}`, class: 'o' }, g);
    }
  }
  function drawTech(g, p, t) {
    const a = anchor('tech', p.at), L = Math.hypot(a.tx, a.ty) || 1, tx = a.tx / L, ty = a.ty / L;
    const jx = Math.sin(t * 0.7 + p.at * 9) * 0.25, jy = Math.sin(t * 1.1 + p.at * 7) * 0.4;   // 拆件轻浮
    const sx = a.x + a.nx * 2 + jx, sy = a.y + a.ny * 2 + jy;
    if (p.kind === 'shell') {                      // 拆件外壳：与边平行的一段
      el('path', { d: `M${f(sx - tx * 2.6)} ${f(sy - ty * 2.6)}L${f(sx + tx * 2.6)} ${f(sy + ty * 2.6)}`, class: 'o' }, g);
    } else if (p.kind === 'bracket') {             // 阶梯支架
      const o = p.len;
      el('path', { d: `M${f(sx)} ${f(sy)}l${f(a.nx * 1.5)} ${f(a.ny * 1.5)}l${f(tx * 2.4)} ${f(ty * 2.4)}l${f(a.nx * o * 0.5)} ${f(a.ny * o * 0.5)}`, class: 'o d' }, g);
      el('circle', { cx: f(sx + a.nx * (1.5 + o * 0.5 + 1) + tx * 2.4), cy: f(sy + a.ny * (1.5 + o * 0.5 + 1) + ty * 2.4), r: 0.35, class: 'o' }, g);
    } else if (p.kind === 'diamond') {             // 菱角
      const ex = sx + a.nx * p.len, ey = sy + a.ny * p.len, r = 1;
      el('path', { d: `M${f(sx)} ${f(sy)}L${f(ex)} ${f(ey)}M${f(ex + a.nx * r)} ${f(ey + a.ny * r)}l${f(-a.nx * r + tx * r)} ${f(-a.ny * r + ty * r)}l${f(-a.nx * r - tx * r)} ${f(-a.ny * r - ty * r)}l${f(a.nx * r - tx * r)} ${f(a.ny * r - ty * r)}Z`, class: 'o d' }, g);
    } else if (p.kind === 'rod') {                 // 断续杆
      el('path', { d: `M${f(sx)} ${f(sy)}l${f(a.nx * p.len)} ${f(a.ny * p.len)}`, class: 'o dash' }, g);
    } else {                                       // 科技棱刺
      el('path', { d: `M${f(sx - tx * 1.4)} ${f(sy - ty * 1.4)}L${f(sx + a.nx * p.len)} ${f(sy + a.ny * p.len)}L${f(sx + tx * 1.4)} ${f(sy + ty * 1.4)}`, class: 'o' }, g);
    }
  }
  function drawSym(g, cfg, t) {                  // 边外悬浮符号：位置随外框旋转，字保持正立
    (cfg.sym || []).forEach((raw, i) => {
      const str = String(raw == null ? '' : raw); if (!str) return;
      const chars = [...str], show = chars.slice(0, 2).join('');
      const th = (-60 + 60 * (i + (cfg.rot || 0))) * Math.PI / 180, d = 21 + Math.sin(t * 1.6 + i * 1.3) * 0.8;
      const tx = el('text', { x: f(32 + Math.cos(th) * d), y: f(32 + Math.sin(th) * d), 'font-size': chars.length > 1 ? 5.2 : 7, 'text-anchor': 'middle', 'dominant-baseline': 'central', class: 'gl' }, g);
      tx.textContent = show;
      const tt = el('title', {}, tx); tt.textContent = str;
    });
  }
  function drawAcc(g, gFront, a, t) {   // g 在核心之后（被遮），gFront 在核心之前
    if (a.kind === 'antenna') {             // 天线 + 字符泡
      el('path', { d: 'M32 15.4V9.4', class: 'o' }, g);
      el('circle', { cx: 32, cy: 7.6, r: 1.6, class: 'o' }, g);
    } else if (a.kind === 'halo') {
      el('ellipse', { cx: 32, cy: 9.5, rx: 8, ry: 2, class: 'o' }, g);
    } else if (a.kind === 'crown') {
      el('path', { d: 'M25.5 13.2 27.7 10.4 29.9 13.2M29.8 11.6 32 8.8 34.2 11.6M34.1 13.2 36.3 10.4 38.5 13.2', class: 'o' }, g);
    } else if (a.kind === 'orbit') {
      // 立体轨道：后半圈画在核心之后（变淡），前半圈画在核心之前；卫星沿轨道转，转到后面时被核心挡住
      const tr = 'translate(32 32) rotate(-30)';
      el('path', { d: 'M-24 0A24 7.5 0 0 1 24 0', transform: tr, class: 'o dash', opacity: 0.45 }, g);
      el('path', { d: 'M24 0A24 7.5 0 0 1 -24 0', transform: tr, class: 'o' }, gFront);
      const th = t * 0.9, front = Math.sin(th) > 0;
      el('circle', { cx: f(24 * Math.cos(th)), cy: f(7.5 * Math.sin(th)), r: front ? 1.3 : 0.9, transform: tr, class: 'o', opacity: front ? 1 : 0.45 }, front ? gFront : g);
    } else if (a.kind === 'tail') {                // 右下的标签尾
      el('path', { d: 'M43.6 40.3 50 46.5H58', class: 'o d' }, g);
    }
  }

  // 渲染：返回 <svg>。opts.t 为时间（秒），opts.active 为是否在工作（工作时触须摆动更明显）
  function render(cfg, opts) {
    opts = opts || {};
    const svg = el('svg', { viewBox: '0 0 64 64', class: 'pb-av' + (opts.self ? ' self' : ''), 'aria-hidden': 'true' });   // self：自己的形象眼睛标黄（PB-44）
    svg.style.setProperty('--h', cfg.hue);
    const t = opts.t || 0, sleep = !!opts.sleep, amp = (sleep ? 0.15 : (opts.active ? 1.1 : 0.45)) + (opts.ampBoost || 0);   // ampBoost：受击时触须颤动（PB-39）
    const sep = sleep ? 0.6 : 1.1;                 // 休息时两半合拢
    const breath = sleep ? 1 + Math.sin(t * 1.3 + hash(cfg.seed) % 7) * 0.025 : 1;   // 休息时慢呼吸
    const root0 = el('g', { transform: `translate(32 34) scale(${f(breath * 1000) / 1000}) translate(-32 -34)` }, svg);
    const gAcc = el('g', { class: 'acc' }, root0);
    // 遮挡面：核心六边形的实心底，挡住画在它后面的部件（例如轨道环后半圈），形成前后关系
    el('path', { d: 'M32 16.2 45.8 24.1V39.9L32 47.8 18.2 39.9V24.1Z', class: 'occ' }, root0);
    const gF = el('g', { transform: `rotate(${((cfg.rot || 0) % 6) * 60} 32 32)` }, root0);   // 外框按 60° 一格旋转，眼睛保持竖直
    // 与站点标志（WEB-21）同款的待机动画：两半沿斜缝轻轻开合、上下浮动，眨眼时向眼睛收拢
    const ph0 = (hash(cfg.seed) % 1000) / 1000 * 6.28, per = 4.5 + (hash(cfg.seed) % 4);
    const bu = ((t + ph0) % per) / 0.22, b = sleep ? 0 : Math.max(bu < 1 ? Math.sin(Math.PI * bu) : 0, opts.forceBlink || 0);   // forceBlink：受击闭眼
    const fl = Math.sin(t * 1.8 + ph0) * (sleep ? 0.2 : 0.55);
    const sp = sep + Math.abs(fl) * 0.3 - b * 0.9;
    const gT = el('g', { transform: `translate(${f(-NX * sp)} ${f(-NY * sp + fl * 0.6)})` }, gF);
    const gB = el('g', { transform: `translate(${f(NX * sp)} ${f(NY * sp - fl)})` }, gF);
    (cfg.tech || []).forEach(p => drawTech(gT, p, t));
    (cfg.bio || []).forEach(p => drawBio(gB, sleep ? Object.assign({}, p, { bend: p.bend + 1.2 }) : p, t, amp));   // 休息时触须下垂
    el('path', { d: CORE.tech, class: 'ct' }, gT);
    el('path', { d: CORE.bio, class: 'cb' }, gB);
    if (sleep) el('path', { d: CORE.lid, class: 'ce' }, root0);   // 闭眼：一道下弯的眼睑线，无瞳孔
    else {
      const sq = (x) => f(32 + (x - 32) * (1 - b * 0.93));                       // 眨眼：眼睛横向收窄
      const look = Math.sin(t * 0.7 + ph0) * 1.6 + Math.sin(t * 1.9 + ph0) * 0.3;  // 瞳孔左右张望
      el('path', { d: `M32 20.5C${sq(37.8)} 25.5 ${sq(37.8)} 38.5 32 43.5 ${sq(26.2)} 38.5 ${sq(26.2)} 25.5 32 20.5Z`, class: 'ce' }, root0);
      el('path', { d: `M${sq(32 + look)} 28.8V35.2`, class: 'cp', opacity: f(1 - b) }, root0);
    }
    const gFront = el('g', { class: 'acc-front' }, root0);
    (cfg.acc || []).forEach(a => drawAcc(gAcc, gFront, a, t));
    drawSym(root0, cfg, t);
    if (opts.gadget && !sleep) drawGadget(gFront, opts.gadget, t);
    return svg;
  }
  // 线条小工具（PB-45）：从生物侧掏出来，用 2～3 秒，带一点线条特效；u 为 0～1 的进度
  function drawGadget(g, gd, t) {
    const u = gd.u, pop = Math.sin(Math.min(1, Math.min(u, 1 - u) * 6) * Math.PI / 2);   // 掏出与收起
    if (pop <= 0.01) return;
    const k = gd.kind, sw = k === 'hammer' ? Math.sin(u * Math.PI * 6) * 30 : k === 'wrench' ? Math.sin(u * Math.PI * 4) * 22 : 0;
    const G = el('g', { transform: `translate(55 33) scale(${f(pop)}) rotate(${f(sw)})` }, g);
    const o = { class: 'o' };
    if (k === 'wrench') {
      el('path', Object.assign({ d: 'M0 5V-3M-2.4 -3.4A2.7 2.7 0 1 1 2.4 -3.4' }, o), G);
      for (let i = 0; i < 3; i++) { const a = -1.9 + i * 0.6 + Math.sin(t * 9 + i) * 0.2, r0 = 5, r1 = 5 + 2.5 * Math.abs(Math.sin(u * 18 + i)); el('path', Object.assign({ d: `M${f(Math.cos(a) * r0)} ${f(Math.sin(a) * r0 - 4)}L${f(Math.cos(a) * r1)} ${f(Math.sin(a) * r1 - 4)}` }, o), G); }
    } else if (k === 'lens') {
      el('circle', Object.assign({ cx: -1, cy: -1.5, r: 2.8 }, o), G); el('path', Object.assign({ d: 'M1 0.6 3.6 3.4' }, o), G);
      const x = -8 + 16 * ((u * 2.5) % 1); el('path', { d: `M${f(x)} -8V5`, class: 'o d', opacity: 0.6 }, G);
    } else if (k === 'pen') {
      el('path', Object.assign({ d: 'M-3 3 2.6 -2.6M-3 3-3.6 3.6' }, o), G);
      let d = 'M-3.6 3.6'; for (let i = 1; i <= 8; i++) { const x = -3.6 - i * 1.1 * u * 1.6; d += `L${f(x)} ${f(3.6 + Math.sin(i * 1.3 + t * 3) * 1.2)}`; }
      el('path', { d, class: 'o d', opacity: f(0.8 * (1 - u)) }, G);
    } else if (k === 'hammer') {
      el('path', Object.assign({ d: 'M0 5V-2.4M-3 -2.4H3V-5H-3Z' }, o), G);
      const ru = (u * 3) % 1; el('circle', { cx: 0, cy: -3.6, r: f(2 + ru * 7), class: 'o d', opacity: f(1 - ru) }, G);
    } else {   // scope 示波器
      el('rect', Object.assign({ x: -4, y: -3.5, width: 8, height: 6, rx: 1 }, o), G);
      let d = ''; for (let i = 0; i <= 12; i++) { const x = -3.4 + i * 0.57; d += (i ? 'L' : 'M') + f(x) + ' ' + f(-0.5 + Math.sin(i * 0.9 - t * 8) * 1.6); }
      el('path', { d, class: 'o d' }, G);
    }
  }
  const CSS = `.pb-av{overflow:visible;display:block}.pb-av *{fill:none;stroke-linecap:round;stroke-linejoin:round}
.pb-av .occ{fill:var(--pb-occ,#0d0b10);stroke:none}.pb-av .ct{stroke:#9aa4ae;stroke-width:2.2}.pb-av .cb{stroke:#e6eaee;stroke-width:2.2}
.pb-av .ce{stroke:#7fe0d0;stroke-width:2}.pb-av .cp{stroke:#7fe0d0;stroke-width:2.4}.pb-av.self .ce,.pb-av.self .cp{stroke:#f2c94c}
.pb-av .o{stroke:hsl(var(--h) 70% 70%);stroke-width:1.15}.pb-av .o.d{stroke-width:.9}.pb-av .dash{stroke-dasharray:1.8 1.6}
.pb-av .gl{fill:hsl(var(--h) 75% 78%);stroke:none;font-family:system-ui,"Microsoft YaHei",sans-serif;font-weight:600}`;
  root.PBAvatar = { GADGETS: ['wrench', 'lens', 'pen', 'hammer', 'scope'], makeConfig, render, CSS, BIO_KINDS, TECH_KINDS, ACC_KINDS, EDGE_NAMES };
})(window);
