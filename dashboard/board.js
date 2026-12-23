// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// 逑比德协作板大屏演示：三种模式（PB-32/35/42）、形象行为（PB-31/39/40/45）、任务栏（PB-28）
'use strict';
const $ = (id) => document.getElementById(id);
const st = document.createElement('style'); st.textContent = PBAvatar.CSS; document.head.appendChild(st);
const NS = 'http://www.w3.org/2000/svg';
const mk = (tag, attrs, p) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (p) p.appendChild(e); return e; };
const div = (cls, text) => { const d = document.createElement('div'); d.className = cls; if (text != null) d.textContent = text; return d; };
const lerp = (a, b, k) => a + (b - a) * k;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const say = (s) => { $('msg').textContent = s; };
const SYM = (arr) => { const s = ['', '', '', '', '', '']; arr.forEach(([i, c]) => { s[i] = c; }); return s; };
const hashS = (s) => { let h = 2166136261; for (const c of String(s)) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619); } return h >>> 0; };

// ---------- 个人形象 ----------
// PB-57: hosted demos keep all changes in this document only.
const offline = location.protocol === 'file:';
const LIVE = window.PB_LIVE || null;   // PB-68：实时大屏，数据来自快照，第一版只读
const liveRO = () => { say('领取、改范围、指派请用轻量客户端'); return true; };
if ($('restartDemo')) $('restartDemo').onclick = () => location.reload();
if (matchMedia('(max-width:760px)').matches) document.body.classList.add('fold');
const KEY = 'pb-my-avatar';
let mine;
if (offline) try { mine = JSON.parse(localStorage.getItem(KEY)); } catch (e) { mine = null; }
const lookMeta = document.querySelector('meta[name="board-look"]');
if (lookMeta && /^\d{1,3},[0-7]$/.test(lookMeta.content)) {
  const [hue, style] = lookMeta.content.split(',').map(Number);
  mine = PBAvatar.makeConfig('profile-' + style, {hue});
}
// PBE-39：账号里保存的完整形象优先（示例页在元信息里，实时页在初始数据里）
try { const av = window.PB_MY_AVATAR || JSON.parse((document.querySelector('meta[name="board-avatar"]') || {}).content || 'null');
  if (av && Array.isArray(av.sym)) mine = Object.assign(PBAvatar.makeConfig(av.seed || '我'), av); } catch (e) {}
if (!mine || !Array.isArray(mine.sym)) mine = PBAvatar.makeConfig('我', { acc: [] });   // PBE-39：默认不带文字符号

// PBE-39：线上的个人形象在官网个人主页里改；只有本地离线版用页内编辑器
if (!offline) document.querySelectorAll('.tab[data-t="me"]').forEach(b => { b.textContent = '个人形象 ↗'; b.title = '到个人主页修改，保存到账号'; b.dataset.t = 'portal'; });
document.querySelectorAll('.tab').forEach(b => b.onclick = () => {
  if (b.dataset.t === 'portal') { location.href = '/#personal'; return; }
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x === b));
  document.querySelectorAll('section').forEach(s => s.classList.toggle('on', s.id === b.dataset.t));
  document.body.classList.toggle('bm', b.dataset.t === 'board');
  if (b.dataset.t === 'board') { M.me.cfg = mine; dispatchEvent(new Event('resize')); }
});
$('btnSide').onclick = () => document.body.classList.toggle('left');
// PB-52-3：侧栏可收起；收起后边上留一个「«」按钮展开
const setFold = (on) => { document.body.classList.toggle('fold', on); dispatchEvent(new Event('resize')); };
$('fold').onclick = () => setFold(true); $('unfold').onclick = () => setFold(false);

// ---------- 数据：代码模块（手册不在这个模式里，PB-41） ----------
const W = 220, H = 96;
// 示例项目 EasyVtuberStudio 的模块：完整文件清单取自仓库和 HF 桶（tools/gen_modules.py → modules-data.js）
const CODE_MODS = window.PB_MODULES.mods.map(m => ({ ...m, files: [m.root, m.files] }));
const CODE_EDGES = window.PB_MODULES.edges;
// PBE-44：线条模式。静态引用（STATIC_EDGES）/ 运行时探测（PROBE_EDGES）；排版始终按静态引用，切换时位置不跳
const STATIC_EDGES = [...CODE_EDGES], PROBE_EDGES = [...(window.PB_MODULES.probe || [])];
let lineMode = 'static';
function useLines(m) { lineMode = m === 'runtime' && PROBE_EDGES.length ? 'runtime' : 'static'; CODE_EDGES.length = 0; CODE_EDGES.push(...(lineMode === 'runtime' ? PROBE_EDGES : STATIC_EDGES)); }
// PB-58：仅用于演示的工作区，不代表仓库权限。
const demoAreas = LIVE ? [] : [
  {key:'A', label:'交互', color:'#65cbfc', ids:['ui','mocap','art','launch']},
  {key:'B', label:'推理', color:'#ce9bff', ids:['mocap','poser','train','up4','tha3']},
  {key:'C', label:'交付', color:'#ffc674', ids:['launch','pkg','docs','hf','art']}
];
const areasFor = m => demoAreas.filter(a => a.ids.includes(m.id));
for (const mod of CODE_MODS) {
  const sm = mod.smoke;
  if (sm && sm.runs.length > 2) {
    sm.runs = sm.runs.slice(-2);
    sm.state = sm.runs.some(r=>r.result==='run') ? 'testing' : sm.runs.some(r=>r.result==='fail') ? 'failed' : 'built';
  }
}
const KIND_NAME = { code: '代码模块', art: '美术资源（非代码）', doc: '文档（非代码）', store: 'HF 桶（大文件后备，非代码）' };
// PB-52-10：非代码文件按扩展名判断；非代码的模块和子模块画成带交叉的框
const NONCODE = /\.(png|jpe?g|gif|svg|pdf|mp4|zip|pt|onnx|bin|exe|txt|md|json|ya?ml|csv|ttf|otf|ico|wav|mp3)$|(^|\/)LICENSE$/i;
const isNonCode = (f) => NONCODE.test(f);
// 模块自动配色：黄金角错开（PB-38-2）；文件多于 SUB_AT 个自动划分子模块（PB-43、PB-52-7）
const SUB_AT = 30, SUB_MAX = 8, SUB_MIN = 3;
// 自动分子模块：先按第一层目录分；某组仍多于 SUB_AT 个且有下级目录就再往下拆一层；
// 组数超过 SUB_MAX 时把最小的几组并成「其他」；根目录散文件单独一组放最后
// PB-43-5：按目录拆不开时按文件之间的引用聚类（标签传播），最多 SUB_MAX 组；孤立和太小的并进「（其他）」
function refGroups(files, root, refs) {
  if (!refs || !refs.length) return [];
  const idx = new Map(files.map((f, i) => [root + f, i])), nb = files.map(() => new Map());
  refs.forEach(([a, b]) => { const i = idx.get(a), j = idx.get(b); if (i == null || j == null || i === j) return;
    nb[i].set(j, (nb[i].get(j) || 0) + 1); nb[j].set(i, (nb[j].get(i) || 0) + 1); });
  const lab = files.map((_, i) => i);
  for (let it = 0; it < 12; it++) {
    let changed = false;
    files.forEach((_, i) => { if (!nb[i].size) return; const w = new Map();
      nb[i].forEach((n, j) => w.set(lab[j], (w.get(lab[j]) || 0) + n));
      const best = [...w].sort((x, y) => y[1] - x[1] || x[0] - y[0])[0][0];
      if (best !== lab[i]) { lab[i] = best; changed = true; } });
    if (!changed) break;
  }
  const by = new Map(); files.forEach((f, i) => { const k = nb[i].size ? lab[i] : -1; if (!by.has(k)) by.set(k, []); by.get(k).push(f); });
  let list = [...by].filter(([k, fs]) => k >= 0 && fs.length >= SUB_MIN).sort((x, y) => y[1].length - x[1].length).map(([, fs]) => fs);
  const rest = files.filter(f => !list.slice(0, SUB_MAX - 1).some(fs => fs.includes(f)));
  list = list.slice(0, SUB_MAX - 1);
  if (list.length < 2 && !(list.length === 1 && rest.length)) return [];
  const base = (f) => f.split('/').pop();
  return [...list.map((fs, j) => ({ k: '@' + j, fs, name: `引用组 ${j + 1}（${base([...fs].sort((a, b) => a.length - b.length)[0])} 等）` })),
    ...(rest.length ? [{ k: '*', fs: rest }] : [])];
}
function splitSubs(files, how = 'auto', root = '', refs = null) {
  if (how === 'none') return [];
  if (how === 'refs') { const g = refGroups(files, root, refs); return g.map((x, j) => ({ name: x.k === '*' ? '（其他）' : x.name, files: x.fs, j })); }
  const key = (f, depth) => { const p = f.split('/'); return p.length > depth ? p.slice(0, depth).join('/') : '.'; };
  let groups = new Map(); files.forEach(f => { const k = key(f, 1); if (!groups.has(k)) groups.set(k, { k, depth: 1, fs: [] }); groups.get(k).fs.push(f); });
  for (let changed = true; changed;) {
    changed = false;
    for (const g of [...groups.values()]) {
      if (g.k === '.' || g.k.endsWith('…') || g.fs.length <= SUB_AT || groups.size >= SUB_MAX) continue;
      const kids = new Map(); g.fs.forEach(f => { const k = key(f, g.depth + 1); const kk = k === '.' || k.split('/').length <= g.depth ? g.k + '/…' : k; if (!kids.has(kk)) kids.set(kk, []); kids.get(kk).push(f); });
      if (kids.size < 2 || groups.size - 1 + kids.size > SUB_MAX + 2) continue;   // 拆不开或拆得太碎就不拆
      groups.delete(g.k); kids.forEach((fs, k) => groups.set(k, { k, depth: g.depth + 1, fs })); changed = true;
    }
  }
  let list = [...groups.values()].sort((x, y) => (x.k === '.') - (y.k === '.') || y.fs.length - x.fs.length);
  const tooMany = () => list.length > SUB_MAX || list.some(g => g.fs.length < SUB_MIN && g.k !== '.' && list.length > 4);
  if (tooMany()) {
    const keep = [], rest = [];
    list.forEach(g => (g.k !== '.' && (g.fs.length < SUB_MIN || keep.length >= SUB_MAX - 2) ? rest : keep).push(g));
    if (rest.length > 1) list = [...keep, { k: '*', fs: rest.flatMap(g => g.fs) }]; else list = [...keep, ...rest];
  }
  if (list.length < 2 && how === 'auto') {                              // 文件都在同一层：改按引用聚类
    const g = refGroups(files, root, refs); if (g.length) return g.map((x, j) => ({ name: x.k === '*' ? '（其他）' : x.name, files: x.fs, j }));
  }
  return list.map((g, j) => ({ name: g.k === '.' ? '（根目录）' : g.k === '*' ? '（其他）' : g.k.replace(/\/…$/, '') + '/', files: g.fs, j }));
}
// PB-43-5：子模块索引、折叠状态（存在本浏览器）、子模块在画布上的位置
const SUB_BY = {};
const FOLDED = new Set((() => { try { return JSON.parse(localStorage.getItem('pb.fold') || '[]'); } catch (e) { return []; } })());
const saveFold = () => { try { localStorage.setItem('pb.fold', JSON.stringify([...FOLDED].slice(-200))); } catch (e) {} };
const SUB_HOW = { auto: '自动', dir: '按目录', refs: '按引用', none: '不分' };
function subObj(id) {
  const r = SUB_BY[id]; if (!r) return null;
  const m = r.m; if (!m.subs || m.folded || !m.subs.includes(r.s)) return m;
  return { id, x: m.x + 10 + (r.s.j % 2) * 110, y: m.y + 56 + Math.floor(r.s.j / 2) * 40, w: 104, h: 32, sub: true, parent: m };
}
const parentOf = (id) => (SUB_BY[id] ? SUB_BY[id].m.id : id);
const rangeHas = (t, id) => (t.range || []).some(r => r === id || parentOf(r) === id);
// ----2026-12-19 00:01 动态更新真实模块 BH-80s
function prepareCodeModule(m,i) {
  m.hue = Math.round((205 + i * 137.508) % 360);
  m.w = W; m.h = H; m.subs = null; m.folded = false;
  const how = (window.PB_LAYOUT || {})['subs:' + m.id] || 'auto';     // PB-43-5：板上保存的划分方式
  if (m.files[1].length > SUB_AT || (how !== 'auto' && how !== 'none' && m.files[1].length >= 2 * SUB_MIN)) {
    const subs = splitSubs(m.files[1], how, m.files[0] || '', window.PB_FILE_REFS);
    if (subs.length >= 2) m.subs = subs.map(s => ({ ...s, id: m.id + '/' + s.name, noncode: s.files.filter(isNonCode).length > s.files.length * 0.6 }));
  }
  (m.subs || []).forEach(s => { SUB_BY[s.id] = { m, s }; });
  if (m.subs && FOLDED.has(m.id)) m.folded = true;
  if (m.subs && !m.folded) { const rows = Math.ceil(m.subs.length / 2); m.w = 236; m.h = 58 + rows * 40; }
}
CODE_MODS.forEach(prepareCodeModule);
// ----2026-12-19 00:01 动态更新真实模块 BH-80e
// 自动排版（PB-52-8，2026-12-18 16:55 改为星型）：越多人同时在改、接口越多、越复杂的代码模块越靠中间；
// 非代码（美术、文档、HF 桶）放最外圈，摆在与它相连的模块的方向上；最后把重叠的框推开
function isTall() { const c = document.getElementById('cv'), r = c && c.getBoundingClientRect(); return !!r && r.height > r.width; }   // 同 portrait()，载入时还没定义
function autoLayout(mods, edges, tall = isTall()) {                   // PBE-50：竖屏时纵向排开
  const by = Object.fromEntries(mods.map(m => [m.id, m])), nb = Object.fromEntries(mods.map(m => [m.id, new Set()]));
  edges.forEach(e => { if (by[e.a] && by[e.b]) { nb[e.a].add(e.b); nb[e.b].add(e.a); } });
  const editors = (m) => new Set([...(m.work || []).map(w => w[0]), ...TASKS_SEED.filter(t => (t.range || []).includes(m.id) && t.claimer).map(t => t.claimer),
    ...edges.filter(e => e.hot && (e.a === m.id || e.b === m.id)).flatMap(e => e.hot)]).size;
  mods.forEach(m => { m.score = m.kind === 'code' ? 3 * editors(m) + 1.5 * nb[m.id].size + Math.log2(m.files[1].length + 1) : -1; });
  const code = mods.filter(m => m.kind === 'code').sort((a, b) => b.score - a.score), other = mods.filter(m => m.kind !== 'code');
  if(!code.length && other.length)code.push(other.shift());
  const hub = code[0], ring = code.slice(1);
  // 内圈的顺序：从分最高的开始，每次接上和已排的连得最多的那个，相连的模块挨在一起
  const order = [];
  const left = new Set(ring.map(m => m.id));
  while (left.size) {
    const last = order[order.length - 1];
    let best = null, bv = -1;
    left.forEach(id => { const v = (last ? (nb[last].has(id) ? 10 : 0) : 0) + [...nb[id]].filter(x => order.includes(x)).length * 3 + by[id].score * 0.1; if (v > bv) { bv = v; best = id; } });
    order.push(best); left.delete(best);
  }
  const C = [0, 0], span = (m) => Math.hypot(m.w || W, m.h || H);
  const r1 = Math.max(span(hub) / 2 + 60 + Math.max(...ring.map(span)) / 2, order.reduce((s, id) => s + span(by[id]) * 0.8, 0) / (2 * Math.PI));
  const ang = {};
  order.forEach((id, k) => { const a = -Math.PI / 2 + 2 * Math.PI * k / order.length; ang[id] = a; });
  ang[hub.id] = null;
  const kx = tall ? 0.5 : 1, ky = tall ? 1.5 : 0.82;
  const place = (m, a, rad) => { m.x = C[0] + Math.cos(a) * rad * kx - (m.w || W) / 2; m.y = C[1] + Math.sin(a) * rad * ky - (m.h || H) / 2; };
  place(hub, 0, 0); order.forEach(id => place(by[id], ang[id], r1));
  // 外圈：朝着相连模块的平均方向
  const r2 = r1 + Math.max(...mods.map(span)) * 0.9 + 40;
  other.forEach((m, k) => {
    const ns = [...nb[m.id]].filter(id => ang[id] != null);
    let a = ns.length ? Math.atan2(ns.reduce((s, id) => s + Math.sin(ang[id]), 0), ns.reduce((s, id) => s + Math.cos(ang[id]), 0)) : 2 * Math.PI * k / other.length;
    ang[m.id] = a; place(m, a, r2);
  });
  if (edges.some(e => by[e.a] && by[e.b])) refineLayout(mods.filter(m => nb[m.id].size || m === hub), edges.filter(e => by[e.a] && by[e.b]), by, LAYOUT_DIM, tall);   // PBE-34；没连线的另放（PBE-36）
  // 推开重叠：矩形两两检查，沿重叠较小的方向各让一半；中心模块不动
  const G = 36;
  for (let it = 0; it < 120; it++) {
    let moved = false;
    for (let i = 0; i < mods.length; i++) for (let j = i + 1; j < mods.length; j++) {
      const A = mods[i], B = mods[j];
      const ox = Math.min(A.x + A.w + G, B.x + B.w + G) - Math.max(A.x, B.x), oy = Math.min(A.y + A.h + G, B.y + B.h + G) - Math.max(A.y, B.y);
      if (ox <= 0 || oy <= 0) continue;
      moved = true;
      const kA = A === hub ? 0 : B === hub ? 1 : 0.5, kB = 1 - kA;
      if (ox < oy) { const d = (A.x + A.w / 2 < B.x + B.w / 2 ? -1 : 1) * ox; A.x += d * kA; B.x -= d * kB; }
      else { const d = (A.y + A.h / 2 < B.y + B.h / 2 ? -1 : 1) * oy; A.y += d * kA; B.y -= d * kB; }
    }
    if (!moved) break;
  }
  // ----2026-12-19 03:15 没连线的模块散在主图里 PBE-36s
  const lone = mods.filter(m => !nb[m.id].size && m !== hub);
  if (lone.length && lone.length < mods.length) {                     // 整齐码放在主图右侧
    const main = mods.filter(m => !lone.includes(m));
    const mx = Math.max(...main.map(m => m.x + (m.w || W))), my0 = Math.min(...main.map(m => m.y)), my1 = Math.max(...main.map(m => m.y + (m.h || H)));
    const cw = Math.max(...lone.map(m => m.w || W)) + 24, ch = Math.max(...lone.map(m => m.h || H)) + 24;
    const rows = Math.max(1, Math.floor((my1 - my0) / ch)), cols = Math.ceil(lone.length / rows);
    lone.sort((a, b) => (a.kind === b.kind ? 0 : a.kind === 'code' ? -1 : 1) || String(a.name).localeCompare(String(b.name)));
    if (tall) {                                                         // PBE-50：竖屏时码放在主图下方
      const mx0 = Math.min(...main.map(m => m.x)), per = Math.max(1, Math.floor((mx - mx0) / cw));
      lone.forEach((m, k) => { m.x = mx0 + (k % per) * cw; m.y = my1 + 120 + Math.floor(k / per) * ch; m.z = 0; m.lone = true; });
    } else lone.forEach((m, k) => { m.x = mx + 120 + Math.floor(k / rows) * cw; m.y = my0 + (k % rows) * ch; m.z = 0; m.lone = true; });
    void cols;
  }
  // ----2026-12-19 03:15 没连线的模块散在主图里 PBE-36e
  const x0 = Math.min(...mods.map(m => m.x)), y0 = Math.min(...mods.map(m => m.y));
  mods.forEach(m => { m.x = Math.round(m.x - x0 + 40); m.y = Math.round(m.y - y0 + 40); });
}
// ----2026-12-19 03:00 按连线排版：力导向收拢 + 对换减少交叉 PBE-34s
// PBE-35：排版按维数计算，现在画 2 维（LAYOUT_DIM=2），以后三维化只改成 3 并换渲染层；模块都带 z（2 维时为 0）
const LAYOUT_DIM = 2;
function refineLayout(mods, edges, by, dim = LAYOUT_DIM, tall = false) {
  const n = mods.length, idx = new Map(mods.map((m, i) => [m.id, i])), D = [...Array(dim).keys()];
  const sq = (k) => Math.sin(k * 2.399963) * 40;                      // 第三维的确定性初值（黄金角），不用随机数
  const P = mods.map((m, i) => D.map(d => d === 0 ? m.x + (m.w || W) / 2 : d === 1 ? m.y + (m.h || H) / 2 : (m.z ?? sq(i + d))));
  const R = mods.map(m => Math.hypot(m.w || W, m.h || H) / 2);
  const E = edges.map(e => [idx.get(e.a), idx.get(e.b), Math.log2(2 + (parseInt(e.label) || 1))]);
  const gap = 70, deg = mods.map(() => 0); E.forEach(([a, b]) => { deg[a]++; deg[b]++; });
  const sub = (a, b) => D.map(d => a[d] - b[d]), len = (v) => Math.hypot(...v) || 0.01;
  const squash = D.map(d => d === (tall ? 0 : 1) ? (tall ? 3 : 1.3) : 1);   // 屏幕偏宽：纵向收得更紧；竖屏反过来（PBE-50）
  for (let it = 0, T = 60; it < 300; it++, T *= 0.985) {
    const F = P.map(() => D.map(() => 0));
    const c = D.map(d => P.reduce((s, p) => s + p[d], 0) / n);
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {       // 只在近处互斥：按方框大小留出间距
      const v = sub(P[i], P[j]), d = len(v), want = R[i] + R[j] + gap;
      if (d > want * 1.6) continue;
      const f = (want * 1.6 - d) * 0.22;
      D.forEach(k => { F[i][k] += v[k] / d * f; F[j][k] -= v[k] / d * f; });
    }
    E.forEach(([a, b, w]) => {                                         // 连线吸引：越多引用拉得越紧
      const v = sub(P[b], P[a]), d = len(v), f = (d - (R[a] + R[b] + gap)) * 0.04 * w;
      D.forEach(k => { F[a][k] += v[k] / d * f; F[b][k] -= v[k] / d * f; });
    });
    for (let i = 0; i < n; i++) {                                      // 向中心的弱引力；没连线的收得更紧
      const g = deg[i] ? 0.02 : 0.06;
      D.forEach(k => { F[i][k] += (c[k] - P[i][k]) * g * squash[k]; });
      const l = len(F[i]); if (l > T) D.forEach(k => { F[i][k] *= T / l; });
      D.forEach(k => { P[i][k] += F[i][k]; });
    }
  }
  // 交叉按屏幕上的投影算（前两维）
  const EX = [...E].sort((x, y) => y[2] - x[2]).slice(0, 120);      // 线很多时只按引用最多的 120 条数交叉，排版不卡
  const cross = () => { let c = 0; const S = EX.map(([a, b]) => [P[a], P[b], a, b]);
    const ccw = (A, B, C) => (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0]);
    for (let i = 0; i < S.length; i++) for (let j = i + 1; j < S.length; j++) { const [p1, p2, a1, b1] = S[i], [p3, p4, a2, b2] = S[j];
      if (a1 === a2 || a1 === b2 || b1 === a2 || b1 === b2) continue;
      if (ccw(p1, p3, p4) !== ccw(p2, p3, p4) && ccw(p1, p2, p3) !== ccw(p1, p2, p4)) c++; }
    return c; };
  let best = cross();
  for (let pass = 0; pass < 2 && best > 0; pass++) {                  // 对换大小相近的两块，交叉变少就留下
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      if (Math.abs(R[i] - R[j]) > 40) continue;
      [P[i], P[j]] = [P[j], P[i]]; const c = cross();
      if (c < best) best = c; else [P[i], P[j]] = [P[j], P[i]];
    }
  }
  mods.forEach((m, i) => { m.x = P[i][0] - (m.w || W) / 2; m.y = P[i][1] - (m.h || H) / 2; m.z = dim > 2 ? P[i][2] : 0; });
  return best;
}
// ----2026-12-19 03:00 按连线排版：力导向收拢 + 对换减少交叉 PBE-34e
const TASKS_SEED = LIVE ? [] : [{ range: ['mocap', 'ui'], claimer: 'b' }, { range: ['poser', 'pkg'] }];   // 与下面 TASKS 的初始范围一致
autoLayout(CODE_MODS, CODE_EDGES);
const CODE2DOC = LIVE ? {} : { launch: 'PP', ui: 'UD', mocap: 'TQ', poser: 'CM', train: 'CM', up4: 'CM', tha3: 'TQ', pkg: 'AL', art: 'BH', docs: 'TQ', hf: 'AL' };

// ---------- 数据：手册条目模式，横排列出手册（PB-42） ----------
const MANS = window.PB_MANUALS;
const DOC_COLS = LIVE ? [] : [   // 示例项目的文档，按二级标题切成条目（tools/gen_sample_project.py）
  { id: 'CM', name: '代码地图（CM）', entries: null },
  { id: 'BH', name: 'Bug 热点（BH）', entries: null },
  { id: 'TQ', name: '排障问答（TQ）', entries: null },
  { id: 'UD', name: '对话框安全（UD）', entries: null },
  { id: 'AL', name: '附件布局（AL）', entries: null },
  { id: 'PP', name: '推送前检查（PP）', entries: null }
].map((c, i) => ({ ...c, kind: 'col', hue: Math.round((205 + i * 137.508) % 360), i }));
const ENTRY = {};
DOC_COLS.forEach(c => {
  const list = c.entries ? c.entries.map(([id, title]) => ({ id, title, body: '' })) : MANS[c.id].entries;
  c.items = list.map(e => (ENTRY[c.id + ':' + e.id] = { id: c.id + ':' + e.id, eid: e.id, col: c.id, title: e.title, body: e.body || '', open: false, kind: 'entry' }));
});
const FOLD = 12;
function layoutManual() {
  const P = portrait(); let py = 10;                                  // PBE-47：竖屏时各本手册从上往下叠放
  DOC_COLS.forEach(c => {
    if (P) { c.x = 40; c.y = py; } else { c.x = 40 + c.i * 280; c.y = 10; }
    c.w = 252; let y = c.y + 46;
    c.items.forEach((e, n) => {
      e.hidden = !c.more && n >= FOLD && !e.open;          // 长手册先显示前 FOLD 条，其余折叠
      if (e.hidden) return;
      e.x = c.x + 9; e.y = y; e.w = 234; e.h = e.open ? 22 + 15 * snippet(e).length + 20 : 22; y += e.h + 4;
    });
    c.foldY = y; if (c.items.length > FOLD) y += 26;
    c.h = y - c.y + 6;
    if (P) py = c.y + c.h + 70;
  });
}
function snippet(e) {
  const txt = e.body.replace(/\*\*|~~|`|\|/g, '').replace(/\s+/g, ' ').trim() || '（这一节没有正文）';
  const out = []; for (let i = 0; i < txt.length && out.length < 4; i += 17) out.push(txt.slice(i, i + 17));
  return out;
}
const MAN_EDGES = [];
{ // 条目之间的互相引用 → 按手册两两汇总成一条线，标出引用处数
  const cnt = new Map();
  Object.values(ENTRY).forEach(e => (e.body.match(/\b(CM|BH|TQ|UD|AL|PP)-\d+/g) || []).forEach(r => {
    const col = r.split('-')[0];
    if (col === e.col || !DOC_COLS.some(c => c.id === col)) return;
    const key = [e.col, col].sort().join('>'); cnt.set(key, (cnt.get(key) || 0) + 1);
  }));
  cnt.forEach((n, key) => { const [a, b] = key.split('>'); MAN_EDGES.push({ a, b, label: `${n} 处引用`, kind: 'doc' }); });
}

// ---------- 成员 ----------
const M = {};
function addMember(k, name, cfg, state, extra) {
  M[k] = Object.assign({ k, name, cfg, state, x: 0, y: 0, vx: 0, vy: 0, ax: 0, ay: 0, script: [], ph: Math.random() * 6.28, mod: null, entry: null, task: null, carry: null, lastR: -1e9, hitT: -9, gT: -9, gNext: 5 + Math.random() * 20 }, extra || {});
}
const C = (seed, sym, acc, rot) => PBAvatar.makeConfig(seed, { sym: SYM(sym), acc: acc || [], rot: rot || 0 });
if (!LIVE) {
addMember('a', '成员甲', C('成员-甲', [[4, '甲']]), 'orbit', { mod: 'launch', entry: 'PP:PP-1' });
addMember('b', '成员乙', C('成员-乙', [[1, 'B'], [4, 'β']], [{ kind: 'antenna' }], 1), 'box', { mod: 'mocap', entry: 'TQ:TQ-3', task: 'pb-7f3a' });
addMember('c', 'Mika', C('mika', [[0, '♪'], [3, 'M']], [{ kind: 'halo' }]), 'orbit', { mod: 'poser', entry: 'CM:CM-2' });
addMember('d', '成员丁', C('成员-丁', [[5, '丁']], [{ kind: 'crown' }], 2), 'orbit', { mod: 'ui', entry: 'UD:UD-1' });
addMember('e', '美术小林', C('xiaolin', [[0, '🎨'], [2, '林']], [{ kind: 'orbit' }]), 'orbit', { mod: 'art', entry: 'BH:BH-1' });
addMember('i', 'Nora', C('nora', [[1, 'N'], [3, '✦']]), 'wander');
addMember('j', '成员庚', C('成员-庚', [[2, '庚']], [], 3), 'wander');
}
addMember('me', '我', mine, 'wander');
if (!LIVE) {
addMember('f', '成员戊', C('成员-戊', [[4, '戊']]), 'rest');
addMember('g', 'Kai', C('kai', [[1, 'K']], [{ kind: 'antenna' }]), 'rest');
addMember('h', '成员己', C('成员-己', [[0, '己'], [3, '☾']], [{ kind: 'halo' }], 5), 'rest');
}
if (LIVE) window.PBLiveInit(M, addMember);
Object.values(M).forEach(m => { if (m.state === 'rest') m.offline = true; });
const hue = (m) => `hsl(${m.cfg.hue} 70% 68%)`;
const SLOTS = LIVE ? 99 : 6;   // 演示团队的空位数（PB-18）；还没上线的人不计入（PB-40-3）
const usedSlots = () => Object.values(M).filter(m => !m.offline && (m.state === 'orbit' || m.state === 'box')).length;

// PBE-52：任务的四个状态
const TASK_ST = { pending: '未领取', claimed: '正在进行', verifying: '完成并正在验证', verified: '完成并充分验证' };
const taskShown = (t) => !t.unlisted && t.state !== 'verified';   // 还排进待办的任务
const oneMod = (t) => !!t.range && new Set(t.range.map(parentOf)).size < 2;   // PBE-58：只含一个模块
const areaShown = (t) => taskShown(t) && t.state !== 'verifying' && !oneMod(t);   // PBE-52-3、PBE-58：还要画区域的任务
const TASKS = LIVE ? [] : [
  { id: 'pb-7f3a', title: '面捕转换输出新 pose 格式', desc: '主 UI 与面捕转换之间的 pose 向量加上眨眼置信度', state: 'claimed', poster: 'd', claimer: 'b', range: ['mocap', 'ui'], src: 'claimed' },
  { id: 'pb-2c91', batch: '启动与部署整理', title: '统一 TensorRT 引擎缓存目录', desc: '缓存路径写进同一份配置，THA4 推理与打包脚本同时改', state: 'pending', poster: 'a', range: ['poser', 'pkg'], src: 'auto' },
  { id: 'pb-91e0', title: '透明输出窗换配色', desc: '加载动画与输出窗边框跟随新的配色', state: 'pending', poster: 'e', range: null, src: 'none', guess: ['art', 'ui'] },
  { id: 'pb-c08d', batch: '启动与部署整理', title: '启动参数整理成一份配置', desc: '各脚本的启动参数集中到同一份配置文件', state: 'verified', note: '全套测试通过，两台机器各试用一天', poster: 'a', claimer: 'e', range: null, src: 'none' }
];
if (!LIVE) M.b.carry = TASKS[0];
const SRC = { auto: '发布时自动画', claimed: '领取后补画', manual: '手动画', none: '未画' };

// ---------- 视图与坐标 ----------
let mode = 'code', MODS = CODE_MODS, EDGES = CODE_EDGES, byId = {};
let vx = 20, vy = 110, vs = 1;
const applyView = () => $('world').setAttribute('transform', `translate(${vx} ${vy}) scale(${vs})`);
const cvr = () => $('cv').getBoundingClientRect();
const portrait = () => { const r = cvr(); return r.height > r.width; };   // PBE-47：画布高大于宽算竖屏
const w2c = (wx, wy) => { const r = cvr(); return [r.left + vx + wx * vs, r.top + vy + wy * vs]; };
const c2w = (cx, cy) => { const r = cvr(); return [(cx - r.left - vx) / vs, (cy - r.top - vy) / vs]; };
const viewIds = (ids) => mode === 'manual' ? [...new Set(ids.map(c => CODE2DOC[c] || CODE2DOC[parentOf(c)]).filter(Boolean))] : ids;
const CODE_BY = Object.fromEntries(CODE_MODS.map(m => [m.id, m]));
const nameOf = (id) => SUB_BY[id] ? SUB_BY[id].m.name + ' / ' + SUB_BY[id].s.name : (byId[id] || CODE_BY[id] || DOC_COLS.find(c => c.id === id))?.name || id || "未分类";
function viewMod(m) {
  if (mode === 'git') return byId['wip-' + m.k] || byId['c:' + window.PB_REPO.branches.main];
  if (mode === 'manual') { const e = byId[m.entry]; return (e && !e.hidden) ? e : byId[CODE2DOC[m.mod]]; }   // 条目被折叠时绕整份手册
  return byId[m.mod] || subObj(m.mod);                                 // PB-43-5：绕具体子模块悬浮
}
function boxFor(ids) {
  const ms = ids.map(id => byId[id] || (altOn() ? byId[parentOf(id)] : subObj(id))).filter(Boolean).map(boxOf);      // PBE-43：矩阵 / 弦图里按视图中的位置；PB-43-5：子模块范围
  if (!ms.length) return { x0: 0, y0: 0, x1: 10, y1: 10 };
  return { x0: Math.min(...ms.map(m => m.x)) - 18, y0: Math.min(...ms.map(m => m.y)) - 30, x1: Math.max(...ms.map(m => m.x + (m.w || W))) + 18, y1: Math.max(...ms.map(m => m.y + (m.h || H))) + 18 };
}
function boxC(ids) { const b = boxFor(viewIds(ids)), [x0, y0] = w2c(b.x0, b.y0), [x1, y1] = w2c(b.x1, b.y1); return { x0, y0, x1, y1 }; }
// PB-52-11：手册模式下任务范围是一组手册列，各列分别框起来再用虚线连上，不画一个把中间无关列也包进去的大框
function boxesFor(ids) { return mode === 'manual' ? viewIds(ids).map(id => boxFor([id])) : [boxFor(viewIds(ids))]; }
function boxesC(ids) { return boxesFor(ids).map(b => { const [x0, y0] = w2c(b.x0, b.y0), [x1, y1] = w2c(b.x1, b.y1); return { x0, y0, x1, y1 }; }); }

// ---------- 连线：短的直虚线，跨模块或很远的绕曲线（PB-38-3） ----------
const center = (m) => [m.x + (m.w || W) / 2, m.y + (m.h || H) / 2];
function crosses(a, b, A, B) {
  for (const o of MODS) {
    if (o === A || o === B || o.kind === 'col' || !o.w) continue;
    for (let k = 1; k < 20; k++) { const x = lerp(a[0], b[0], k / 20), y = lerp(a[1], b[1], k / 20); if (x > o.x - 6 && x < o.x + o.w + 6 && y > o.y - 6 && y < o.y + o.h + 6) return true; }
  }
  return false;
}
function edgePath(A, B, shortHint) {
  const a = center(A), b = center(B), d = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const short = shortHint != null ? shortHint : (d < 1.6 * Math.max(A.w || W, B.w || W) && !crosses(a, b, A, B));
  if (short) return { d: `M${a[0]} ${a[1]}L${b[0]} ${b[1]}`, mx: (a[0] + b[0]) / 2, my: (a[1] + b[1]) / 2, short: true };
  const nx = -(b[1] - a[1]) / d, ny = (b[0] - a[0]) / d, off = Math.min(140, d * 0.28);
  const pick = (s) => [ (a[0] + b[0]) / 2 + nx * off * s, (a[1] + b[1]) / 2 + ny * off * s ];
  const c1 = pick(1), c2 = pick(-1);
  const bad = (c) => crosses(a, c, A, B) + crosses(c, b, A, B);
  const c = bad(c1) <= bad(c2) ? c1 : c2;
  return { d: `M${a[0]} ${a[1]}Q${c[0]} ${c[1]} ${b[0]} ${b[1]}`, mx: 0.25 * a[0] + 0.5 * c[0] + 0.25 * b[0], my: 0.25 * a[1] + 0.5 * c[1] + 0.25 * b[1], short: false };
}
// 手册列之间：从列顶部出发；相邻两列画直虚线，隔得远的从上方绕弧线
function colEdge(A, B) {
  const [L, R] = A.i < B.i ? [A, B] : [B, A], gap = R.i - L.i;
  if (portrait()) {                                                  // PBE-47：上下叠放时，相邻的连底边和顶边，隔开的从左侧绕行
    const cx = L.x + L.w / 2;
    if (gap === 1) { const y0 = L.y + L.h, y1 = R.y; return { d: `M${cx} ${y0}L${cx} ${y1}`, mx: cx + 56, my: (y0 + y1) / 2 + 10, short: true }; }
    const lx = L.x - 18 - gap * 16, ya = L.y + 22, yb = R.y + 22;
    return { d: `M${L.x} ${ya}C${lx} ${ya} ${lx} ${yb} ${R.x} ${yb}`, mx: lx - 6, my: (ya + yb) / 2, short: false };
  }
  if (gap === 1) { const y = L.y + 22; return { d: `M${L.x + L.w} ${y}L${R.x} ${y}`, mx: (L.x + L.w + R.x) / 2, my: y + 16, short: true }; }
  const ax = L.x + L.w / 2, bx = R.x + R.w / 2, top = L.y - 30 - gap * 22;
  return { d: `M${ax} ${L.y}C${ax} ${top} ${bx} ${top} ${bx} ${R.y}`, mx: (ax + bx) / 2, my: L.y - 4 - gap * 16, short: false };
}
const edgeEls = [];
// ----2026-12-19 10:20 连线同色、没有层次，又乱又读不出信息 PBE-41s
// 按目录层级捆绑（Holten 2006）：来源 → 各级父目录的中心 → 共同上级 → 目标，捆绑强度 BUNDLE
const BUNDLE = 0.8;
const dirsOf = (root) => { const parts = String(root || '').replace(/\/$/, '').split('/'), out = []; for (let i = 1; i < parts.length; i++) out.push(parts.slice(0, i).join('/') + '/'); return out; };
function bundlePts(S, T, cen) {
  const a = center(S), b = center(T), as = dirsOf(S.root), at = dirsOf(T.root);
  let k = 0; while (k < as.length && k < at.length && as[k] === at[k]) k++;
  const via = [...as.slice(k).reverse(), ...(k ? [as[k - 1]] : []), ...at.slice(k)].map(d => cen(d)).filter(Boolean);
  if (!via.length) { const r = edgePath(S, T, null); if (r.short) return [a, b];
    return [a, [2 * r.mx - (a[0] + b[0]) / 2, 2 * r.my - (a[1] + b[1]) / 2], b]; }
  const P = [a, ...via, b], N = P.length - 1;
  return P.map((p, i) => [BUNDLE * p[0] + (1 - BUNDLE) * (a[0] + (b[0] - a[0]) * i / N), BUNDLE * p[1] + (1 - BUNDLE) * (a[1] + (b[1] - a[1]) * i / N)]);
}
function sampleSpline(P) {                                         // 二次 B 样条（中点法），返回折线点
  if (P.length === 2) return [P[0], P[1]];
  const mid = (u, v) => [(u[0] + v[0]) / 2, (u[1] + v[1]) / 2], out = [P[0]];
  let s = P[0];
  for (let i = 1; i < P.length - 1; i++) {
    const c = P[i], e = i === P.length - 2 ? P[P.length - 1] : mid(P[i], P[i + 1]);
    for (let t = 1; t <= 8; t++) { const u = t / 8; out.push([(1 - u) * (1 - u) * s[0] + 2 * u * (1 - u) * c[0] + u * u * e[0], (1 - u) * (1 - u) * s[1] + 2 * u * (1 - u) * c[1] + u * u * e[1]]); }
    s = e;
  }
  return out;
}
function taperPath(Q, w0) {                                        // 起点 w0、终点约三分之一的锥形
  if (Q.length === 2) Q = [Q[0], [(Q[0][0] + Q[1][0]) / 2, (Q[0][1] + Q[1][1]) / 2], Q[1]];
  const K = Q.length - 1, L = [], R = [];
  Q.forEach((q, k) => { const p0 = Q[Math.max(0, k - 1)], p1 = Q[Math.min(K, k + 1)], dx = p1[0] - p0[0], dy = p1[1] - p0[1], l = Math.hypot(dx, dy) || 1;
    const w = Math.max(0.6, w0 * (1 - 0.65 * k / K)) / 2, nx = -dy / l * w, ny = dx / l * w;
    L.push([q[0] + nx, q[1] + ny]); R.push([q[0] - nx, q[1] - ny]); });
  const f = (p) => p[0].toFixed(1) + ' ' + p[1].toFixed(1);
  return 'M' + L.map(f).join('L') + 'L' + R.reverse().map(f).join('L') + 'Z';
}
// ----2026-12-19 10:20 连线同色、没有层次 PBE-41e
function layoutEdges() {
  const cache = {}, cen = (d) => { if (d in cache) return cache[d];
    const ms = MODS.filter(m => m.kind !== 'entry' && String(m.root || '').startsWith(d));
    return (cache[d] = ms.length ? [ms.reduce((s, m) => s + center(m)[0], 0) / ms.length, ms.reduce((s, m) => s + center(m)[1], 0) / ms.length] : null); };
  edgeEls.forEach(({ e, p, tx }) => {
    const A = byId[e.a], B = byId[e.b];
    if (mode === 'code' && e.n && A && B) {                         // PBE-41：捆绑 + 锥形
      const [S, T] = e.src === e.b ? [B, A] : [A, B], Q = sampleSpline(bundlePts(S, T, cen)), q = Q[Math.floor(Q.length / 2)];
      p.setAttribute('d', taperPath(Q, e.w0 || 2)); p.parentNode.classList.remove('short');
      if (tx) { tx.setAttribute('x', q[0]); tx.setAttribute('y', q[1] - 6); }
      return;
    }
    const r = mode === 'manual' ? colEdge(A, B) : edgePath(A, B, null);
    p.setAttribute('d', r.d); p.parentNode.classList.toggle('short', r.short);
    if (tx) { tx.setAttribute('x', r.mx); tx.setAttribute('y', r.my - 6); }
  });
}

// ---------- 画协作板 ----------
let mdrag = null, dragMoved = false;
// PBE-53：选中的工作区；拖过的模块记下位置，重新排版后放回原处
let picked = null;
const MOVED = new Map();
const pickedTask = () => TASKS.find(t => t.id === picked && t.range && areaShown(t));
function pickArea(t) {
  picked = t ? t.id : null;
  for (const g of $('ranges').children) g.classList.toggle('picked', g.dataset.task === picked);
}
const areaMods = (t) => [...new Set(t.range.map(id => byId[id] ? id : parentOf(id)))].filter(id => byId[id]);
function placeMod(id, x, y) {
  MOVED.set(id, [x, y]);
  for (const m of new Set([byId[id], CODE_BY[id]])) if (m) { m.x = x; m.y = y; if (m.el) m.el.setAttribute('transform', `translate(${x} ${y})`); }
}
const keepMoved = () => CODE_MODS.forEach(m => { const p = MOVED.get(m.id); if (p) [m.x, m.y] = p; });
// ----2026-12-18 17:43 避免切换滞后、文字遮挡和选中错位 BH-11s
function toggleMyTask(t) {
  if (LIVE) return liveRO();
  if (!t || (t.busy && !t.claimer) || t.unlisted) return;
  if (t.state === 'verified' || t.state === 'verifying') return say(`${t.id} ${TASK_ST[t.state]}，要改先退回`);
  if (M.me.task === t.id) {
    leaveTask(M.me);
  } else {
    if (M.me.task || M.me.script.length) return;
    if (usedSlots() >= SLOTS) return say('暂无空位');
    if (!t.range && t.guess?.length) { t.range = t.guess; t.src = 'claimed'; }
    joinTask(M.me,t);
  }
  M.me.arrive = true;
  if (mode === 'git') { drawBoard(); fitView(); }
}
function focusTask(t) {
  if (document.body.classList.contains('fold')) setFold(false);
  window.showPane('tasks');
  document.querySelectorAll('.task.focused').forEach(el => el.classList.remove('focused'));
  t.el.classList.add('open','focused');
  t.el.scrollIntoView({block:'nearest'});
}
function renderRanges() {
  const g = $('ranges'); g.replaceChildren();
  if (mode === 'git') return;
  if (altOn()) { if (codeView === 'chord') drawBoard(); return; }   // PBE-43：弦图自己画工作区虚线框
  TASKS.forEach(t => {
    if (!t.range || !areaShown(t)) return;
    const bs = boxesFor(t.range); if (!bs.length) return;               // 范围在当前模式里没有对应块
    const col = t.state !== 'pending' && M[t.claimer] ? hue(M[t.claimer]) : '#6b7580';
    const gg = mk('g', { class: 'range' + (t.id === picked ? ' picked' : '') }, g);
    gg.dataset.task = t.id;
    gg.addEventListener('dblclick', e => {
      toggleMyTask(e.target.closest('text') ? t : taskBoxAt(e.clientX,e.clientY));
    });
    bs.forEach((b, k) => {
      if (mode === 'manual') { b = { x0: b.x0 + 8, y0: b.y0 + 2 + (TASKS.indexOf(t) % 3) * 6, x1: b.x1 - 8, y1: b.y1 - 10 - (TASKS.indexOf(t) % 3) * 6 }; }
      mk('rect', { x: b.x0, y: b.y0, width: b.x1 - b.x0, height: b.y1 - b.y0, rx: 16, stroke: col }, gg);
      if (k) { const p = bs[k - 1]; mk('path', { d: `M${p.x1 - 8} ${p.y0 + 14}H${b.x0}`, class: 'rlink', stroke: col }, gg); }
    });
    mk('text', { x: bs[0].x0 + 12, y: bs[0].y0 + (mode === 'manual' ? -4 : 18), fill: col }, gg).textContent = `${t.id} ${t.title}${t.state === 'pending' ? '（未领取）' : ''}`;
  });
}
function drawBoard() {
  const keep = focusId; drawBoard0();                                   // PBE-37：重画后保留高亮
  if (hitIds.length) markHits(hitIds);
  const m = keep && byId[keep]; if (m && altOn()) { m.pinned = true; focusAlt(m.id); } else if (m && m.el) { m.pinned = true; m.el.classList.add('sel'); focusMod(m); } else focusMod(null);
}
// ----2026-12-19 11:05 依赖矩阵和弦图画在大屏画布上，不用独立窗口 PBE-41 PBE-43s
let codeView = 'graph';                                               // 代码模块模式下的视图：连线图 / 依赖矩阵 / 环形弦图
const altOn = () => mode === 'code' && codeView !== 'graph';
const boxOf = (m) => (altOn() && m.alt) || m;                         // 形象、视野、空白区都按当前视图里模块的位置
const SVGNS = 'http://www.w3.org/2000/svg';
function svgAdd(parent, tag, at, txt) { const e = document.createElementNS(SVGNS, tag); for (const k in at) e.setAttribute(k, at[k]); if (txt != null) e.textContent = txt; parent.appendChild(e); return e; }
function altPick(m) { if (!m) return; showPanel(m, true); focusAlt(m.id); }
function focusAlt(id) { focusId = id; const g = $('mods'); g.classList.toggle('hov', !!id);
  g.querySelectorAll('[data-a]').forEach(p => p.classList.toggle('on', p.dataset.a === id || p.dataset.b === id)); }
const altName = (m, k) => { const t = String(m.name || m.id); return t.length > k ? '…' + t.slice(-(k - 1)) : t; };
// PBE-43-3 弦图标题避让
const textW = (t, px) => [...t].reduce((a, c) => a + (c.charCodeAt(0) > 0x2e7f ? 1 : .62), 0) * px;   // 估宽，偏大
function spreadAngles(want, gap) {                                     // 已按角度排好的一圈目标角，挪到两两至少隔 gap，总挪动最小、顺序不变
  const n = want.length; if (n < 2) return want.slice();
  gap = Math.min(gap, 2 * Math.PI / n);
  let cut = 0, best = -1; want.forEach((a, i) => { const d = i ? a - want[i - 1] : a + 2 * Math.PI - want[n - 1]; if (d > best) { best = d; cut = i; } });
  const ord = want.map((_, k) => (cut + k) % n), un = ord.map(i => want[i] + (i < cut ? 2 * Math.PI : 0)), blk = [];   // 从最大的空档切开
  un.forEach((a, k) => { let b = { s: a - k * gap, n: 1 }; while (blk.length && blk[blk.length - 1].s / blk[blk.length - 1].n > b.s / b.n) { const p = blk.pop(); b = { s: p.s + b.s, n: p.n + b.n }; } blk.push(b); });
  const x = blk.flatMap(b => Array(b.n).fill(b.s / b.n)).map((v, k) => v + k * gap);
  const over = x[n - 1] - x[0] - (2 * Math.PI - gap);                  // 首尾碰上：按比例收回来
  if (over > 0) { const free = x.map((v, k) => v - x[0] - k * gap), f = free[n - 1] ? Math.max(0, 1 - over / free[n - 1]) : 0; x.forEach((v, k) => { x[k] = x[0] + over / 2 + k * gap + free[k] * f; }); }
  const out = []; ord.forEach((i, k) => { out[i] = x[k] - (i < cut ? 2 * Math.PI : 0); }); return out;
}
function drawAlt() {
  const g = $('mods'), ms = CODE_MODS.filter(m => m.kind !== 'entry').sort((a, b) => String(a.root).localeCompare(String(b.root)));
  ms.forEach(m => { m.alt = null; m.el = null; }); g.setAttribute('class', 'alt ' + codeView);
  const E = CODE_EDGES.filter(e => e.n && byId[e.a] && byId[e.b]);
  const head = svgAdd(g, 'text', { x: 0, y: -26, class: 'altt' }, codeView === 'chord'
    ? `环形弦图 · ${lineMode === 'runtime' ? '运行时调用' : '静态引用'}：弧长 = 连接总量，弦宽 = 两个模块之间的量`
    : `依赖矩阵 · ${lineMode === 'runtime' ? '运行时调用' : '静态引用'}：行引用列，颜色越深越多`);
  if (codeView === 'matrix') {
    const S = 16, lab = 210, cell = {}; let max = 1;
    E.forEach(e => [[e.a, e.b, e.ab], [e.b, e.a, e.ba]].forEach(([a, b, n]) => { if (n) { cell[a + '\n' + b] = n; max = Math.max(max, n); } }));
    ms.forEach((m, i) => { svgAdd(g, 'text', { x: lab - 6, y: lab + i * S + 12, 'text-anchor': 'end', class: 'lab' }, altName(m, 26));
      svgAdd(g, 'text', { x: 0, y: 0, class: 'lab', transform: `translate(${lab + i * S + 11} ${lab - 6}) rotate(-60)` }, altName(m, 26));
      m.alt = { x: lab - 200, y: lab + i * S - 2, w: 196, h: S + 4 }; });
    ms.forEach((a, i) => ms.forEach((b, j) => {
      const v = cell[a.id + '\n' + b.id];
      const r = svgAdd(g, 'rect', { x: lab + j * S, y: lab + i * S, width: S - 1, height: S - 1, rx: 2, class: v ? 'c' : '',
        fill: v ? `hsl(${a.hue} 65% ${70 - 45 * Math.log1p(v) / Math.log1p(max)}%)` : (i === j ? '#2a2630' : '#17131c') });
      if (v) { r.dataset.a = a.id; r.dataset.b = b.id; svgAdd(r, 'title', {}, `${a.name} 引用 ${b.name}：${v}${lineMode === 'runtime' ? ' 次调用' : ' 处'}`); r.onclick = (ev) => { ev.stopPropagation(); altPick(a); }; }
    }));
    window.ALT_BOX = { x0: -10, y0: -50, x1: lab + ms.length * S + 10, y1: lab + ms.length * S + 10 };
    return;
  }
  const tot = {}; E.forEach(e => { tot[e.a] = (tot[e.a] || 0) + e.n; tot[e.b] = (tot[e.b] || 0) + e.n; });
  let ring = ms.filter(m => tot[m.id]); const lone = ms.filter(m => !tot[m.id]);   // 没有连接的不上圆环，码在旁边（PBE-36）
  // PBE-43-2：画了工作区（任务范围）后，同一工作区的扇区排到一起；一个模块在几个工作区里时归第一个
  const areas = TASKS.filter(t => t.range && areaShown(t)).map(t => ({ t, ids: new Set(viewIds(t.range)) })).filter(a => a.ids.size);
  const grp = (m) => { const k = areas.findIndex(a => a.ids.has(m.id)); return k < 0 ? areas.length : k; };
  ring = ring.map((m, i) => [grp(m), i, m]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2]);
  const R = Math.max(260, ring.length * 14), cx = R + 260, cy = R + 200;
  const pad = ring.length > 1 ? 0.012 : 0, sum = ring.reduce((a, m) => a + tot[m.id], 0) || 1, span = 2 * Math.PI - pad * ring.length;
  const arc = {}; let a0 = -Math.PI / 2;
  ring.forEach(m => { const w = span * tot[m.id] / sum; arc[m.id] = { a0, a1: a0 + w, cur: a0 }; a0 += w + pad; });
  const pt = (a, r) => [cx + Math.cos(a) * r, cy + Math.sin(a) * r], f = (q) => q[0].toFixed(1) + ' ' + q[1].toFixed(1);
  const pos = new Map(ring.map((m, i) => [m.id, i])), seg = {};
  ring.forEach(m => { const mine = E.filter(e => e.a === m.id || e.b === m.id).sort((p, q) => {
      const o = (e) => ((pos.get(e.a === m.id ? e.b : e.a) - pos.get(m.id)) + ring.length) % ring.length; return o(q) - o(p); });
    mine.forEach(e => { const A = arc[m.id], w = (A.a1 - A.a0) * e.n / tot[m.id]; (seg[m.id] = seg[m.id] || new Map()).set(e, [A.cur, A.cur + w]); A.cur += w; }); });
  const gR = svgAdd(g, 'g', { class: 'ribbons' }), gA = svgAdd(g, 'g', { class: 'arcs' });
  E.forEach(e => {
    const [s0, s1] = seg[e.a].get(e), [t0, t1] = seg[e.b].get(e), src = byId[e.src || e.a];
    const d = `M${f(pt(s0, R))}A${R} ${R} 0 ${s1 - s0 > Math.PI ? 1 : 0} 1 ${f(pt(s1, R))}Q${cx} ${cy} ${f(pt(t0, R))}A${R} ${R} 0 ${t1 - t0 > Math.PI ? 1 : 0} 1 ${f(pt(t1, R))}Q${cx} ${cy} ${f(pt(s0, R))}Z`;
    const p = svgAdd(gR, 'path', { d, class: 'rb', fill: `hsl(${src ? src.hue : 200} 62% 62%)` }); p.dataset.a = e.a; p.dataset.b = e.b;
    svgAdd(p, 'title', {}, `${byId[e.a].name} → ${byId[e.b].name}：${e.ab || 0}\n${byId[e.b].name} → ${byId[e.a].name}：${e.ba || 0}${e.runtime ? '\n' + e.label : ''}`);
  });
  const rl = R + 34 + (areas.length ? 4 + (areas.length - 1) * 7 : 0), marks = [], ext = { x0: cx - R - 60, y0: cy - R - 60, x1: cx + R + 60, y1: cy + R + 60 };   // rl：模块名起点，在最外层虚线框之外
  const grow = (x, y) => { ext.x0 = Math.min(ext.x0, x); ext.x1 = Math.max(ext.x1, x); ext.y0 = Math.min(ext.y0, y); ext.y1 = Math.max(ext.y1, y); };
  const la = spreadAngles(ring.map(m => (arc[m.id].a0 + arc[m.id].a1) / 2), 19 / rl);
  ring.forEach((m, i) => {
    const { a0: s0, a1: s1 } = arc[m.id], r1 = R + 4, r2 = R + 18, big = s1 - s0 > Math.PI ? 1 : 0;
    const ga = svgAdd(gA, 'g', { class: 'ar', 'data-id': m.id });
    svgAdd(ga, 'path', { d: `M${f(pt(s0, r1))}A${r1} ${r1} 0 ${big} 1 ${f(pt(s1, r1))}L${f(pt(s1, r2))}A${r2} ${r2} 0 ${big} 0 ${f(pt(s0, r2))}Z`, fill: `hsl(${m.hue} 62% 58%)` });
    const mid = (s0 + s1) / 2, at = la[i], lp = pt(at, rl), deg = at * 180 / Math.PI, flip = Math.cos(at) < 0, nm = altName(m, 22), len = textW(nm, 15);
    if (rl - r2 > 14 || Math.abs(at - mid) * rl > 1) svgAdd(ga, 'path', { d: `M${f(pt(mid, r2 + 2))}L${f(pt(at, rl - 3))}`, class: 'lead', stroke: `hsl(${m.hue} 40% 50%)` });
    for (let d = 0; d <= len; d += 8) marks.push(pt(at, rl + d)); grow(...pt(at, rl + len));
    svgAdd(ga, 'text', { x: lp[0], y: lp[1], 'text-anchor': flip ? 'end' : 'start', 'dominant-baseline': 'middle', class: 'lab', transform: `rotate(${flip ? deg + 180 : deg} ${lp[0]} ${lp[1]})` }, nm);
    svgAdd(ga, 'title', {}, `${m.name}：${tot[m.id]}`);
    const c = pt(mid, R + 70); m.alt = { x: c[0] - 40, y: c[1] - 20, w: 80, h: 40 };          // 形象停在弧外侧
    ga.onmouseenter = () => { if (!focusId) focusAlt(m.id); }; ga.onmouseleave = () => { if (!byId[focusId] || !byId[focusId].pinned) focusAlt(null); };
    ga.onclick = (ev) => { ev.stopPropagation(); altPick(m); };
  });
  const boxes = [], leads = [];                                        // 已放好的工作区标题和引线（PBE-43-3）
  function placeTitle(u, r1, w) {                                      // 圈外找空位：引线走两个模块名之间，标题不碰名字、标题和引线
    const mid = (u.a0 + u.a1) / 2, cand = [], n = ring.length;
    for (let i = u.i0; i <= u.i + 1; i++) { const p = la[(i - 1 + n) % n] - (i ? 0 : 2 * Math.PI), q = la[i % n] + (i < n ? 0 : 2 * Math.PI); cand.push((p + q) / 2); }
    cand.sort((p, q) => Math.abs(p - mid) - Math.abs(q - mid));
    const hit = (b, [x, y], p) => x > b[0] - p && x < b[2] + p && y > b[1] - p && y < b[3] + p;
    let last;
    for (let r = rl + 12; r < rl + 900; r += 10) for (const c of cand) {
      const [x, y] = pt(c, r), cs = Math.cos(c), side = Math.abs(cs) < .3 ? 0 : Math.sign(cs), yy = side ? y : y + Math.sign(Math.sin(c)) * 13;
      const x0 = side > 0 ? x + 6 : side < 0 ? x - 6 - w : x - w / 2, b = [x0, yy - 10, x0 + w, yy + 10], ln = [];
      for (let q = r1; q <= r; q += 8) ln.push(pt(c, q));
      last = { b, ln, c, r, tx: side > 0 ? x + 6 : side < 0 ? x - 6 : x, ty: yy, anchor: side > 0 ? 'start' : side < 0 ? 'end' : 'middle' };
      if (marks.some(p => hit(b, p, 10)) || leads.some(p => hit(b, p, 4)) || boxes.some(o => b[0] < o[2] + 8 && b[2] > o[0] - 8 && b[1] < o[3] + 3 && b[3] > o[1] - 3 || ln.some(p => hit(o, p, 4)))) continue;
      return last;
    }
    return last;
  }
  areas.forEach((a, k) => {                                          // 每个工作区按连续的几段扇区画虚线框
    const col = a.t.state !== 'pending' && M[a.t.claimer] ? hue(M[a.t.claimer]) : '#9aa4ae', runs = [];
    ring.forEach((m, i) => { if (!a.ids.has(m.id)) return; const L = runs[runs.length - 1];
      if (L && L.i === i - 1) { L.a1 = arc[m.id].a1; L.i = i; } else runs.push({ a0: arc[m.id].a0, a1: arc[m.id].a1, i, i0: i }); });
    const r0 = R - 14 - k * 7, r1 = R + 26 + k * 7, gw = svgAdd(g, 'g', { class: 'wsf', 'data-task': a.t.id });
    const main = runs.reduce((p, u) => !p || u.a1 - u.a0 > p.a1 - p.a0 ? u : p, null);   // 标题挂在最长的一段上
    runs.forEach(u => { const s0 = u.a0 - 0.006, s1 = u.a1 + 0.006, big = s1 - s0 > Math.PI ? 1 : 0;
      svgAdd(gw, 'path', { d: `M${f(pt(s0, r0))}A${r0} ${r0} 0 ${big} 1 ${f(pt(s1, r0))}L${f(pt(s1, r1))}A${r1} ${r1} 0 ${big} 0 ${f(pt(s0, r1))}Z`, stroke: col });
      if (u !== main) return;
      const tt = String(a.t.title || ''), txt = `${a.t.id} ${tt.length > 24 ? tt.slice(0, 23) + '…' : tt}`, p = placeTitle(u, r1, textW(txt, 16));
      boxes.push(p.b); leads.push(...p.ln); grow(p.b[0], p.b[1]); grow(p.b[2], p.b[3]);
      svgAdd(gw, 'path', { d: `M${f(pt(p.c, r1))}L${f(pt(p.c, p.r))}`, class: 'lead', stroke: col });
      svgAdd(gw, 'text', { x: p.tx, y: p.ty, fill: col, 'text-anchor': p.anchor, 'dominant-baseline': 'middle' }, txt); });
  });
  const x0 = Math.max(cx + R + 220, ext.x1 + 40), rows = Math.max(6, Math.floor((2 * R + 200) / 30));
  if (lone.length) svgAdd(g, 'text', { x: x0, y: 14, class: 'lab' }, `没有连接的模块（${lone.length}）`);
  lone.forEach((m, k) => { const gx = x0 + Math.floor(k / rows) * 200, gy = 26 + (k % rows) * 30, gl = svgAdd(g, 'g', { class: 'lone' });
    svgAdd(gl, 'rect', { x: gx, y: gy, width: 188, height: 24, rx: 5, fill: '#17131c', stroke: `hsl(${m.hue} 40% 40%)` });
    svgAdd(gl, 'text', { x: gx + 8, y: gy + 16, class: 'lab' }, altName(m, 24)); m.alt = { x: gx, y: gy, w: 188, h: 24 };
    gl.onclick = (ev) => { ev.stopPropagation(); altPick(m); }; });
  const top = Math.min(-26, ext.y0 - 40), left = Math.min(0, ext.x0 - 20); head.setAttribute('x', left); head.setAttribute('y', top);
  window.ALT_BOX = { x0: left - 10, y0: top - 24, x1: lone.length ? x0 + Math.ceil(lone.length / rows) * 200 : Math.max(cx + R + 260, ext.x1 + 20), y1: Math.max(cy + R + 200, ext.y1 + 20) };
}
// ----2026-12-19 11:05 依赖矩阵和弦图画在大屏画布上，不用独立窗口 PBE-41 PBE-43e
function drawBoard0() {
  $('edges').replaceChildren(); $('mods').replaceChildren(); $('mods').removeAttribute('class'); edgeEls.length = 0;
  if (mode === 'git') { $('ranges').replaceChildren(); drawGit(); return; }
  if (mode === 'manual') { drawManual(); renderRanges(); return; }
  MODS = CODE_MODS; EDGES = CODE_EDGES; byId = Object.fromEntries(MODS.map(m => [m.id, m]));
  if (altOn()) { $('ranges').replaceChildren(); drawAlt(); return; }   // PBE-43：矩阵 / 弦图不画范围
  // PBE-40：线宽按引用数（对数刻度，0.8–18 px）；没有引用数的线保持原宽
  const nOf = (e) => e.n || parseInt(e.label) || 0, nMax = Math.max(1, ...EDGES.map(nOf));
  // PBE-41：少的先画、多的后画；按名次分强 / 中 / 弱三层；线用来源模块的颜色、画成锥形
  const key = lineMode === 'runtime' ? (e) => e.act || 0 : nOf;        // PBE-44：运行时按活跃度分层
  const order = [...EDGES].sort((x, y) => key(x) - key(y)), rank = new Map(order.map((e, i) => [e, i / Math.max(1, order.length - 1)]));
  order.forEach(e => {
    const tier = e.n ? (rank.get(e) >= 0.85 ? ' strong' : rank.get(e) < 0.5 ? ' weak' : ' mid') : '';
    const g = mk('g', { class: `edge ${e.kind}${e.hot ? ' hot' : ''}${e.n ? ' taper' : ''}${tier}` }, $('edges'));
    if (nOf(e)) { e.w0 = 0.8 + 17.2 * Math.log1p(nOf(e)) / Math.log1p(nMax); g.style.setProperty('--ew', e.w0.toFixed(2) + 'px'); }
    if (e.n) { const s = byId[e.src || e.a]; g.style.setProperty('--ec', `hsl(${s ? s.hue : 200} 62% 62%)`); }
    const p = mk('path', {}, g), tx = mk('text', { 'text-anchor': 'middle' }, g);
    tx.textContent = e.label + (e.hot ? `　${e.hot.map(k => M[k].name).join(' + ')} 同时在调` : '');
    edgeEls.push({ e, p, tx });
  });
  MODS.forEach(m => {
    const g = mk('g', { class: `mod ${m.kind}`, transform: `translate(${m.x} ${m.y})` }, $('mods'));
    m.el = g; g.dataset.id = m.id; g.style.setProperty('--mh', m.hue);
    mk('rect', { class: 'box', width: m.w, height: m.h, rx: 12 }, g);
    if (m.kind !== 'code') mk('path', { class: 'xcross', d: `M10 10L${m.w - 10} ${m.h - 10}M${m.w - 10} 10L10 ${m.h - 10}` }, g);   // 非代码：带交叉的框
    mk('path', { class: 'bar', d: `M14 1.2H${m.w - 14}` }, g);
    mk('text', { class: 't', x: 14, y: 28 }, g).textContent = m.name;
    areasFor(m).forEach((a,i) => {
      const y = 8+i*24;
      mk('rect',{class:'areaFlag',x:-18,y,width:18,height:22,rx:4,fill:a.color},g);
      mk('text',{x:-9,y:y+15,'text-anchor':'middle',fill:'#11131c','font-weight':700,'font-size':13},g).textContent = a.key;
    });
    mk('text', { class: 'k', x: 14, y: 46 }, g).textContent = KIND_NAME[m.kind] + ' · ' + m.files[1].length + ' 个文件' + (m.subs ? ` · ${m.folded ? '已折叠' : '分为'} ${m.subs.length} 个子模块` : '');
    if (m.subs) {                                                       // PB-43-5：右上角小三角折叠 / 展开
      const fg = mk('g', { class: 'fold', transform: `translate(${m.w - 26} 8)` }, g);
      mk('rect', { width: 20, height: 20, rx: 5 }, fg);
      mk('path', { d: m.folded ? 'M7 5L14 10L7 15Z' : 'M5 7L15 7L10 14Z' }, fg);
      mk('title', {}, fg).textContent = m.folded ? '展开子模块' : '折叠子模块';
      fg.addEventListener('mousedown', (ev) => ev.stopPropagation());
      fg.addEventListener('dblclick', (ev) => ev.stopPropagation());
      fg.addEventListener('click', (ev) => { ev.stopPropagation(); toggleFold(m); });
    }
    if (m.kind === 'code') {   // PB-52-14：冒烟测试状态，轻量客户端上报（smoke_report）
      const sm = m.smoke || { state: 'none', runs: [] }, nf = sm.runs.filter(x => x.result === 'fail').length, np = sm.runs.filter(x => x.result === 'pass').length;
      const txt = { built: `冒烟 ✓ ${np}/${sm.runs.length} · 构建完成`, failed: `冒烟 ✗ ${nf} 个失败`, testing: `冒烟测试中 ${np}/${sm.runs.length}`, none: '未做冒烟测试' }[sm.state];
      mk('text', { class: 'smoke ' + sm.state, x: m.w - 12, y: m.subs && !m.folded ? 46 : m.h - 12, 'text-anchor': 'end' }, g).textContent = m.subs ? txt.split(' · ')[0] : txt;
    }
    (m.folded ? [] : m.subs || []).forEach(s => {
      const sx = 10 + (s.j % 2) * 110, sy = 56 + Math.floor(s.j / 2) * 40;
      const sg = mk('g', { class: 'sub', transform: `translate(${sx} ${sy})` }, g);
      mk('rect', { width: 104, height: 32, rx: 7 }, sg);
      if (s.noncode) mk('path', { class: 'xcross', d: 'M5 5L99 27M99 5L5 27' }, sg);
      const nm = s.name.length > 12 ? '…' + s.name.slice(-11) : s.name;
      mk('text', { x: 8, y: 20 }, sg).textContent = `${nm} ${s.files.length}`;
    });
    g.addEventListener('mousedown', (ev) => { if (ev.button === 0 && (ev.shiftKey || pickedOver(ev.clientX, ev.clientY, m) || taskOverMod(ev.clientX, ev.clientY, m))) return; ev.stopPropagation(); mdrag = { m, sx: ev.clientX, sy: ev.clientY, ox: m.x, oy: m.y, moved: false }; });   // PB-58-5：任务赢时交给画布
    g.addEventListener('mouseenter', () => { if (!mdrag && !adrag) showPanel(m, false); });
    g.addEventListener('click', (ev) => { ev.stopPropagation(); if (dragMoved) { dragMoved = false; return; } if (taskOverMod(ev.clientX, ev.clientY, m)) return; showPanel(m, true); });
    g.addEventListener('dblclick', (ev) => { ev.stopPropagation(); const tk = taskOverMod(ev.clientX, ev.clientY, m); if (tk) return toggleMyTask(tk); if (window.PBOpenModule) window.PBOpenModule(m.id); });   // PBE-27：双击打开模块内大屏
    g.addEventListener('mouseleave', () => { if (!m.pinned) $('panel').classList.remove('on'); });
  });
  layoutEdges(); renderRanges();
}
function toggleFold(m) {
  if (m.folded) FOLDED.delete(m.id); else FOLDED.add(m.id);
  saveFold(); prepareCodeModule(m, CODE_MODS.indexOf(m)); drawBoard();
}
// PB-43-5：模块面板里改子模块划分；实时大屏经主页存到协调服务，演示页只在本页
async function setSubsHow(m, how) {
  const key = 'subs:' + m.id;
  if (LIVE) {
    if (!window.PBSetLayout) return say('现在改不了子模块划分');
    const ok = await window.PBSetLayout(key, how);
    if (!ok) return say('没存上：只有板上成员能改，或稍后再试');
  }
  window.PB_LAYOUT = Object.assign({}, window.PB_LAYOUT || {}); if (how === 'auto') delete window.PB_LAYOUT[key]; else window.PB_LAYOUT[key] = how;
  prepareCodeModule(m, CODE_MODS.indexOf(m)); drawBoard(); showPanel(m, true);
  say(`「${m.name}」的子模块改为${SUB_HOW[how]}` + (LIVE ? '，全板都会看到' : '（演示页只在本页生效）'));
}
// PB-43-5：实时大屏的任务范围如果正好是某个模块里的几个子目录，就记成子模块
function subRangeOf(globs) {
  const dirs = (globs || []).map(g => String(g).replace(/\*\*$/, '').replace(/\*$/, ''));
  if (!dirs.length || dirs.some(d => !d.endsWith('/'))) return null;
  const hit = dirs.map(d => { for (const m of CODE_MODS) for (const s of m.subs || []) if ((m.files[0] || '') + s.name === d) return s.id; return null; });
  return hit.every(Boolean) && new Set(hit.map(parentOf)).size === 1 ? [...new Set(hit)] : null;
}
function drawManual() {
  layoutManual();
  MODS = [...DOC_COLS, ...Object.values(ENTRY)]; EDGES = MAN_EDGES; byId = Object.fromEntries(MODS.map(m => [m.id, m]));
  EDGES.forEach(e => { const g = mk('g', { class: 'edge doc mref' }, $('edges')); const p = mk('path', {}, g), tx = mk('text', { 'text-anchor': 'middle' }, g); tx.textContent = e.label; edgeEls.push({ e, p, tx }); });
  DOC_COLS.forEach(c => {
    const g = mk('g', { class: 'mcol' }, $('mods')); g.style.setProperty('--mh', c.hue);
    mk('rect', { class: 'box', x: c.x, y: c.y, width: c.w, height: c.h, rx: 12 }, g);
    mk('path', { class: 'bar', d: `M${c.x + 14} ${c.y + 1.2}H${c.x + c.w - 14}` }, g);
    mk('text', { class: 't', x: c.x + 14, y: c.y + 28 }, g).textContent = c.name + `　${c.items.length} 条`;
    if (c.items.length > FOLD) {
      const ft = mk('text', { x: c.x + 18, y: c.foldY + 15, class: 'mfold' }, g);
      ft.textContent = c.more ? '收起' : `还有 ${c.items.length - FOLD} 条，展开`;
      ft.addEventListener('click', (ev) => { ev.stopPropagation(); c.more = !c.more; drawBoard(); });
    }
    c.items.forEach(e => {
      if (e.hidden) return;
      const eg = mk('g', { class: 'ment' + (e.open ? ' open' : ''), transform: `translate(${e.x} ${e.y})` }, g);
      mk('rect', { width: e.w, height: e.h, rx: 6 }, eg);
      mk('text', { x: 8, y: 15, class: 'eid' }, eg).textContent = e.eid;
      mk('text', { x: 62, y: 15, class: 'etl' }, eg).textContent = [...e.title].slice(0, 12).join('') + ([...e.title].length > 12 ? '…' : '');
      if (e.open) {
        snippet(e).forEach((l, i) => { mk('text', { x: 8, y: 36 + i * 15, class: 'esn' }, eg).textContent = l; });
        const a = mk('text', { x: 8, y: e.h - 8, class: 'eopen' }, eg); a.textContent = '在侧栏打开 →';
        a.addEventListener('click', (ev) => { ev.stopPropagation(); if (window.openEntry(e.col, e.eid)) return; if (LIVE && window.PBOpenDocEntry) return window.PBOpenDocEntry(e); say('这一条没有正文'); });   // PBE-38
      }
      eg.addEventListener('click', (ev) => { ev.stopPropagation(); e.open = !e.open; drawBoard(); });
    });
  });
  layoutEdges();
}
// PBE-37：单击模块高亮它的连线和相连模块，其余变暗；传 null 取消
let focusId = null;
function focusMod(m) {
  focusId = m ? m.id : null; const w = $('world'); w.classList.toggle('focusing', !!m);
  MODS.forEach(x => x.el && x.el.classList.remove('lit'));
  edgeEls.forEach(({ e, p }) => { const on = !!m && (e.a === m.id || e.b === m.id); p.parentNode && p.parentNode.classList.toggle('lit', on);
    if (on) [e.a, e.b].forEach(id => { const o = byId[id]; if (o && o.el) o.el.classList.add('lit'); }); });
  if (altOn()) focusAlt(m ? m.id : null);                             // PBE-43：矩阵 / 弦图里只亮它的弦或行列
}
function showPanel(m, pin) {
  MODS.forEach(x => { x.pinned = false; if (x.el) x.el.classList.remove('sel'); });
  if (pin) { m.pinned = true; if (m.el) m.el.classList.add('sel'); focusMod(m); }
  const p = $('panel'); p.replaceChildren();
  const h = document.createElement('h3'); h.textContent = m.name; p.appendChild(h);
  const areas = areasFor(m);
  if (areas.length) p.appendChild(div('meta','工作区 · '+areas.map(a => a.key+' '+a.label).join(' / ')));
  p.appendChild(div('meta', KIND_NAME[m.kind] + ' · 悬浮查看，点击固定，可拖动'));
  const ul = document.createElement('ul'), li = document.createElement('li'); li.className = 'dir';
  const sp = document.createElement('span'); sp.textContent = m.files[0]; li.appendChild(sp);
  const sub = document.createElement('ul');
  const list = m.subs ? m.subs.map(s => s.name + `（${s.files.length} 个文件）`) : m.files[1];
  list.forEach(fn => {
    const x = document.createElement('li'); x.textContent = (isNonCode(fn) || m.kind !== 'code' ? '⊠ ' : '') + fn; x.className = 'flink';
    x.onclick = (ev) => { ev.stopPropagation(); window.openFilePath(m.files[0] + fn); };
    const w = m.work.find(([, f]) => f === fn || (m.subs && f.startsWith(fn.split('（')[0])));
    if (w) { const s = document.createElement('span'); s.className = 'who'; s.textContent = '← ' + M[w[0]].name + '：' + w[2]; x.appendChild(s); }
    sub.appendChild(x);
  });
  li.appendChild(sub); ul.appendChild(li); p.appendChild(ul);
  if (m.kind === 'code' && mode === 'code' && m.files[1].length >= 2 * SUB_MIN) {   // PB-43-5
    const cur = (window.PB_LAYOUT || {})['subs:' + m.id] || 'auto', row = div('meta subhow', '子模块：');
    Object.entries(SUB_HOW).forEach(([k, label]) => { const b = document.createElement('button'); b.textContent = label; b.className = k === cur ? 'on' : '';
      b.onclick = (ev) => { ev.stopPropagation(); if (k !== cur) setSubsHow(m, k); }; row.appendChild(b); });
    p.appendChild(row);
  }
  const sm = m.smoke;
  if (m.kind === 'code' && sm) {
    const hd = { built: '冒烟测试：构建完成，下面是用过的脚本', failed: '冒烟测试：有失败', testing: '冒烟测试：进行中', none: '冒烟测试：还没有' }[sm.state];
    p.appendChild(div('meta smokehd ' + sm.state, hd + '（轻量客户端 smoke_report 上报）'));
    if (sm.state !== 'none') {
      const tl = document.createElement('ul'); tl.className = 'smokes';
      sm.runs.forEach(x => {
        const li2 = document.createElement('li'); li2.className = x.result;
        li2.textContent = `${{ pass: '✓', fail: '✗', run: '…' }[x.result]} ${x.script}`;
        const w2 = document.createElement('span'); w2.className = 'who'; w2.textContent = `${M[x.who] ? M[x.who].name : x.who} · ${x.when}`; li2.appendChild(w2);
        li2.title = x.cmd; li2.onclick = (ev) => { ev.stopPropagation(); window.openFilePath(m.files[0] + x.script); };
        tl.appendChild(li2);
      });
      p.appendChild(tl);
    }
  }
  p.classList.add('on'); p.classList.toggle('pin', !!pin); placePanel(m);   // PBE-27-5：只是悬停时面板不挡鼠标
}
// ----2026-12-20 20:40 面板不盖住它说明的模块，双击才能落在同一个模块上 PBE-27-5s
function placePanel(m) {
  const p = $('panel'); ['left', 'right', 'top', 'bottom', 'maxHeight'].forEach(k => p.style[k] = '');
  const host = p.offsetParent; if (!m.el || !host) return;
  const br = host.getBoundingClientRect(), mr = m.el.getBoundingClientRect(), w = p.offsetWidth, h = p.offsetHeight;
  const rest = document.querySelector('.rest'), rb = rest && rest.getClientRects().length ? rest.getBoundingClientRect().bottom - br.top + 10 : 14;
  const spots = [{ right: 14, top: 14 }, { left: 14, top: rb }, { right: 14, bottom: 44 }];   // 右上 → 左侧休息区下方 → 右下
  const others = MODS.filter(x => x !== m && x.el).map(x => x.el.getBoundingClientRect());
  const over = (s) => {
    const hh = Math.min(h, br.height - (s.top != null ? s.top : s.bottom) - 14);
    const x = s.left != null ? br.left + s.left : br.right - s.right - w, y = s.top != null ? br.top + s.top : br.bottom - s.bottom - hh;
    const a = (r) => Math.max(0, Math.min(x + w, r.right) - Math.max(x, r.left)) * Math.max(0, Math.min(y + hh, r.bottom) - Math.max(y, r.top));
    return a(mr) * 1000 + others.reduce((n, r) => n + a(r), 0);      // 先不挡它说明的模块，再尽量少挡别的
  };
  const best = spots.reduce((a, b) => over(b) < over(a) ? b : a);   // 挡得一样多时用靠前的
  if (best === spots[0]) return;
  for (const k in best) p.style[k] = best[k] + 'px';
  if (best.left != null) p.style.right = 'auto';
  if (best.bottom != null) p.style.top = 'auto';
  p.style.maxHeight = `calc(100% - ${(best.top != null ? best.top : best.bottom) + 14}px)`;
}
// ----2026-12-20 20:40 面板不盖住它说明的模块，双击才能落在同一个模块上 PBE-27-5e
$('cv').addEventListener('click', () => { focusMod(null); MODS.forEach(x => { x.pinned = false; if (x.el) x.el.classList.remove('sel'); }); $('panel').classList.remove('on'); });

// ---------- git 树模式（PB-35） ----------
let gitBounds;
function drawGit() {
  const R = window.PB_REPO, byH = Object.fromEntries(R.commits.map(c => [c.h, c])), pos = {}, nodes = [];
  const main = []; for (let h = R.branches.main; h; h = byH[h].parent) main.unshift(h);
  // PB-52-9：真实拓扑。合并提交的第二父（PR 分支上的提交）画在上方一行，从分叉点出去、在合并点合回
  let gx = 90, lane = 0;
  main.forEach((h) => {
    const c = byH[h];
    if (c.merge && byH[c.merge]) {
      const side = []; for (let x = c.merge; x && byH[x] && !pos[x] && !main.includes(x); x = byH[x].parent) side.unshift(x);
      const y = lane++ % 2 ? 150 : 110;
      side.forEach(x => { gx += 80; pos[x] = [gx, y]; });
    }
    gx += side0(c) ? 80 : 110; pos[h] = [gx - (main[0] === h ? 0 : 0), 220];
  });
  function side0(c) { return !!(c.merge && byH[c.merge]); }
  Object.entries(R.branches).forEach(([b, head], bi) => {
    if (b === 'main') return;
    const line = []; for (let h = head; h && !pos[h]; h = byH[h].parent) line.unshift(h);
    // PBE-31：双仓项目的第二条主干从左边起画，不一定挂在 main 上
    let ox = -20; line.forEach(h => { const pp = pos[byH[h].parent], y = 90 - (bi - 1) * 60; pos[h] = pp ? [pp[0] + 120, y] : [ox += 110, y]; });
  });
  // ----2026-12-19 02:45 git 树相邻提交说明过长时叠在一起 PBE-32s
  const pushCommits = () => R.commits.forEach(c => { if (pos[c.h]) nodes.push({ id: 'c:' + c.h, kind: 'git', commit: c, x: pos[c.h][0] - 12, y: pos[c.h][1] - 12, w: 24, h: 24, parent: c.parent && 'c:' + c.parent, merge: c.merge && pos[c.merge] && 'c:' + c.merge }); });
  const stagger = () => { const rows = {}; nodes.filter(n => n.kind === 'git').forEach(n => (rows[n.y] = rows[n.y] || []).push(n));
    Object.values(rows).forEach(r => { r.sort((a, b) => a.x - b.x); let prev = null;
      r.forEach(n => { n.stagger = !!(prev && !prev.stagger && n.x - prev.x < 125); prev = n; }); }); };
  // ----2026-12-19 02:45 git 树相邻提交说明过长时叠在一起 PBE-32e
  const P = portrait();                                                // PBE-47：竖屏时时间从上往下走，行变成列
  if (P) Object.keys(pos).forEach(h => { const [x, y] = pos[h]; pos[h] = [y * 1.6, x]; });
  const gc = (ax, ay, bx, by) => { if (P) { const my = (ay + by) / 2; return `M${ax} ${ay}C${ax} ${my} ${bx} ${my} ${bx} ${by}`; } const mx = (ax + bx) / 2; return `M${ax} ${ay}C${mx} ${ay} ${mx} ${by} ${bx} ${by}`; };
  const head = 'c:' + R.branches.main, hx = pos[R.branches.main][0], hy = pos[R.branches.main][1];
  // PBE-60：同批任务合成一组：批次一行，任务缩进列在下面
  const solo = [], groups = new Map();
  TASKS.forEach(t => { if (!t.batch) { if (taskShown(t)) solo.push(t); return; } if (!groups.has(t.batch)) groups.set(t.batch, []); groups.get(t.batch).push(t); });
  groups.forEach((ts, k) => { if (!ts.some(taskShown)) groups.delete(k); });
  const nTask = solo.filter(t => !(t.state !== 'pending' && t.claimer)).length + [...groups.values()].reduce((a, ts) => a + 1.3 + ts.filter(taskShown).length * .7, 0);
  gitHead = pos[R.branches.main];
  const working = Object.values(M).filter(m => (m.state === 'orbit' || m.state === 'box') && !m.offline);
  if (window.pbWebSteps && window.pbWebSteps() > 0 && !working.includes(M.me)) working.push(M.me);
  pushCommits(); if (!P) stagger();
  working.forEach((m, i) => nodes.push({ id: 'wip-' + m.k, kind: 'wip', who: m.k, w: 24, h: 24, parent: head,
    ...(P ? { x: hx + 120 - 12, y: hy + 80 + nTask * 34 + 40 + i * 60 - 12 } : { x: hx + 170 - 12, y: 330 + i * 94 - 12 }) }));
  // PB-52-12：git 树里任务不画框：还没开始的是从主干头拉出的灰线，进行中的是领取人那条虚线分叉
  const tx0 = hx + 12;
  let row = 0;                                                         // 已占的行，单独的任务一行，批次按 PBE-60 排
  groups.forEach((ts, name) => {
    const shown = ts.filter(taskShown), id = 'batch-' + name, top = row + shown.length * .7;
    const at = (r) => P ? { x: hx - 140 - 12, y: hy + 80 + r * 34 - 12 } : { x: tx0 + 150, y: 120 - r * 34 - 12 };
    nodes.push({ id, kind: 'batch', name, tasks: ts, w: 24, h: 24, parent: head, ...at(P ? row : top) });
    shown.forEach((t, k) => { const w = t.claimer && byId_wip(t.claimer); if (t.state !== 'pending' && w) w.task = t;
      const p = at(P ? row + (k + 1) * .7 : top - (k + 1) * .7); nodes.push({ id: 'task-' + t.id, kind: 'task', task: t, batch: name, w: 24, h: 24, parent: id, x: p.x + 24, y: p.y }); });
    row = top + 1.3;
  });
  solo.forEach((t) => {
    const w = t.claimer && byId_wip(t.claimer);
    if (t.state !== 'pending' && w) { w.task = t; return; }
    const i = row++;
    nodes.push({ id: 'task-' + t.id, kind: 'task', task: t, w: 24, h: 24, parent: head,
      ...(P ? { x: hx - 140 - 12, y: hy + 80 + i * 34 - 12 } : { x: tx0 + 150, y: 120 - i * 34 - 12 }) });
  });
  function byId_wip(k) { return nodes.find(n => n.id === 'wip-' + k); }
  MODS = nodes; byId = Object.fromEntries(nodes.map(n => [n.id, n]));
  nodes.filter(n => n.kind === 'task' || n.kind === 'batch').forEach(n => {
    const Pn = byId[n.parent], ax = Pn.x + 12, ay = Pn.y + 12, bx = n.x + 12, by = n.y + 12;
    mk('path', { d: n.batch ? `M${ax} ${ay}V${by}H${bx}` : gc(ax, ay, bx, by), class: 'gl todo' }, $('edges'));
    if (n.kind === 'batch') { mk('text', { x: bx + 10, y: by + 4, class: 'gtask batch' }, $('edges')).textContent = batchLine(n); return; }
    mk('text', { x: bx + 8, y: by + 4, class: 'gtask' }, $('edges')).textContent = `${n.task.id} ${n.task.title}（${TASK_ST[n.task.state]}${n.batch && n.task.state !== 'pending' && M[n.task.claimer] ? ' · ' + M[n.task.claimer].name : ''}）`;
  });
  nodes.filter(n => n.kind === 'wip' && n.task).forEach(n => {
    mk('text', { x: n.x + 12 + 14, y: n.y + 12 + (P ? 20 : -10), class: 'gtask on' }, $('edges')).textContent = `${n.task.id} ${n.task.title}（${TASK_ST[n.task.state]}）`;
  });
  nodes.forEach(n => {
    // ----2026-12-18 17:15 区分未领取任务与成员分支，避免 Git 树中断 BH-8s
    if (!n.parent || n.kind === 'task' || n.kind === 'batch') return; const Pn = byId[n.parent];
    const ax = Pn.x + 12, ay = Pn.y + 12, bx = n.x + 12, by = n.y + 12;
    mk('path', { d: gc(ax, ay, bx, by), class: 'gl' + (n.kind === 'wip' ? ' wip' : '') }, $('edges'));
    if (n.merge) { const Q = byId[n.merge]; mk('path', { d: gc(Q.x + 12, Q.y + 12, bx, by), class: 'gl' }, $('edges')); }
  });
  nodes.forEach(n => {
    const g = mk('g', { class: 'gnode ' + n.kind, transform: `translate(${n.x + 12} ${n.y + 12})` }, $('mods')); n.el = g;
    mk('circle', { r: n.kind === 'task' ? 4 : n.kind === 'batch' ? 6 : n.kind === 'wip' ? 7 : 9 }, g);
    if (n.kind === 'git') {
      const hi = n.stagger ? 14 : 0;                                    // PBE-32：挤在一起时上下错开
      const tm = mk('text', P ? { x: 16, y: 4, class: 'gm' } : { y: -17 - hi, 'text-anchor': 'middle', class: 'gm' }, g); tm.textContent = [...n.commit.msg].slice(0, 9).join('') + (n.commit.msg.length > 9 ? '…' : '');   // PBE-47：竖屏说明放右边
      const full = mk('title', {}, tm); full.textContent = n.commit.msg;
      mk('text', P ? { x: -16, y: 4, 'text-anchor': 'end', class: 'gh' } : { y: 25 + hi, 'text-anchor': 'middle', class: 'gh' }, g).textContent = n.commit.h.length > 12 ? n.commit.h.slice(0, 7) : n.commit.h;
      const tip = Object.entries(R.branches).find(([, h]) => h === n.commit.h);
      if (tip) mk('text', P ? { x: -16, y: 18, 'text-anchor': 'end', class: 'gb' } : { y: 39, 'text-anchor': 'middle', class: 'gb' }, g).textContent = '⎇ ' + tip[0];
      g.addEventListener('click', (ev) => { ev.stopPropagation(); window.openCommit(n.commit.h); });
    } else if (n.kind === 'wip') {
      const m = M[n.who];
      mk('text', { x: 16, y: 4, class: 'gw' }, g).textContent = `refs/pb/${m.mod || 'ui'}/${n.who === 'me' ? 'web-我' : m.name + '-机'}/wip` + (n.who === 'me' ? ` · ${window.pbWebSteps()} 步` : '');
    }
    g.addEventListener('mouseenter', () => showGitPanel(n));
    g.addEventListener('mouseleave', () => $('panel').classList.remove('on'));
  });
  gitBounds = $('world').getBBox();
}
const batchLine = (n) => `${n.name} · ${n.tasks.length} 个任务（${Object.keys(TASK_ST).map(s => [TASK_ST[s], n.tasks.filter(t => t.state === s).length]).filter(x => x[1]).map(x => x[0] + ' ' + x[1]).join('、')}）`;
function showGitPanel(n) {
  const p = $('panel'); p.replaceChildren();
  const h = document.createElement('h3'); p.appendChild(h);
  if (n.kind === 'git') {
    const c = n.commit; h.textContent = c.msg;
    p.appendChild(div('meta', `${M[c.author] ? M[c.author].name : c.author} · ${c.when} · ${c.h} · 点击看 diff`));
    const ul = document.createElement('ul'); Object.keys(c.files).forEach(f => { const li = document.createElement('li'); li.textContent = f; ul.appendChild(li); }); p.appendChild(ul);
  } else if (n.kind === 'batch') {                                     // PBE-60-3
    h.textContent = n.name; p.appendChild(div('meta', batchLine(n)));
    const ul = document.createElement('ul'); n.tasks.forEach(t => { const li = document.createElement('li'); li.textContent = `${t.id} ${t.title}（${TASK_ST[t.state]}）`; ul.appendChild(li); }); p.appendChild(ul);
  } else if (n.kind === 'task') {
    h.textContent = n.task.id + ' ' + n.task.title;
    p.appendChild(div('meta', n.task.desc || '等待领取'));
  } else { h.textContent = M[n.who].name + ' 的影子链'; p.appendChild(div('meta', '这台机器还没进入真实提交的步，提交后并入主干')); }
  // ----2026-12-18 17:15 区分未领取任务与成员分支，避免 Git 树中断 BH-8e
  p.classList.add('on');
}
window.onWebSteps = () => { if (mode === 'git') drawBoard(); };

// 切换模式时把内容整体放进视野
// PBE-32：git 树一键转到最新，缩放到能看清最近约 10 个提交
let gitHead = null;
function gotoLatest() {
  if (mode !== 'git' || !gitHead) return;
  const r = cvr();
  if (portrait()) { vs = Math.max(.3, Math.min(1.2, (r.height - 300) / 1150)); vx = r.width * 0.45 - gitHead[0] * vs; vy = r.height - 300 - gitHead[1] * vs; applyView(); return; }   // PBE-47
  vs = Math.max(.3, Math.min(1.2, (r.width - 260) / 1150));
  vx = r.width - 300 - gitHead[0] * vs; vy = r.height * 0.42 - gitHead[1] * vs; applyView();
}
function fitView() {
  const r = cvr(), xs = MODS.filter(m => m.kind !== 'entry');
  if (!xs.length) return;
  if (mode === 'git') {
    const b = gitBounds, gutter = r.width < 650 ? 44 : 114;
    vs = Math.max(.05,Math.min(1,(r.width-gutter-24)/b.width,(r.height-230)/b.height));
    vx = (r.width-gutter-b.width*vs)/2 - b.x*vs;
    vy = 128 - b.y*vs; applyView(); return;
  }
  let x0 = Math.min(...xs.map(m => m.x)), y0 = Math.min(...xs.map(m => m.y)) - (mode === 'manual' ? 110 : 30);
  let x1 = Math.max(...xs.map(m => m.x + (m.w || W))), y1 = Math.max(...xs.map(m => m.y + (m.h || H)));
  if (altOn() && window.ALT_BOX) ({ x0, y0, x1, y1 } = window.ALT_BOX);   // PBE-43
  const alt = altOn(), top = alt ? 136 : 112, bottom = alt ? 96 : 54;      // PBE-43-3：弦图、矩阵让开休息区和底部图例
  vs = Math.max(.05, Math.min(1, (r.width - 40) / (x1 - x0), (r.height - top - bottom) / (y1 - y0)));
  vx = 20 - x0 * vs + Math.max(0, (r.width - 40 - (x1 - x0) * vs) / 2); vy = top - y0 * vs; applyView();
}
// PB-57：触屏上单指平移，双指以两指中点为锚缩放。
let gesture;
function gestureStart(e) {
  const [a, b = a] = e.touches;
  if (!a) { gesture = null; return; }
  const x = (a.clientX + b.clientX) / 2, y = (a.clientY + b.clientY) / 2;
  gesture = { point: c2w(x, y), scale: vs, distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) };
}
for (const type of ['touchstart', 'touchend', 'touchcancel']) $('cv').addEventListener(type, gestureStart);
$('cv').addEventListener('touchmove', (e) => {
  if (!gesture) return;
  e.preventDefault();
  const [a, b = a] = e.touches, bounds = cvr();
  if (gesture.distance) {
    const ratio = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) / gesture.distance;
    vs = Math.min(4, Math.max(.05, gesture.scale * ratio));
  }
  vx = (a.clientX + b.clientX) / 2 - bounds.left - gesture.point[0] * vs;
  vy = (a.clientY + b.clientY) / 2 - bounds.top - gesture.point[1] * vs;
  applyView();
}, { passive: false });
// ---------- 平移、缩放、拖模块 ----------
let pan = null;
$('cv').addEventListener('wheel', (e) => { e.preventDefault(); const k = Math.exp(-e.deltaY * 0.0015), r = cvr(), px = e.clientX - r.left, py = e.clientY - r.top; vx = px - (px - vx) * k; vy = py - (py - vy) * k; vs *= k; applyView(); }, { passive: false });
// PB-52-2：中键按住拖动视角；左键在空白处拖出矩形 = 画任务范围（框住的模块）
let sel = null, rdrag = null;
const canMove = () => mode === 'code' && !altOn();
// 按下的地方归选中的工作区：按在它的模块上，或按在它的框里且没按到别的模块
function pickedOver(x, y, m) {
  const t = canMove() && pickedTask(); if (!t) return null;
  if (m) return areaMods(t).includes(m.id) ? t : null;
  const b = boxesC(t.range)[0], p = 8;
  return x > b.x0 - p && x < b.x1 + p && y > b.y0 - p && y < b.y1 + p ? t : null;
}
$('cv').addEventListener('mousedown', (e) => {
  if (e.button === 1) { e.preventDefault(); pan = [e.clientX - vx, e.clientY - vy]; return; }
  if (e.button === 0 && e.shiftKey) { sel = { x0: e.clientX, y0: e.clientY, x1: e.clientX, y1: e.clientY }; e.preventDefault(); return; }   // PBE-57-3
  const modEl = e.target.closest('.mod'), onMod = modEl && MODS.find(q => q.el === modEl);
  const held = e.button === 0 ? pickedOver(e.clientX, e.clientY, onMod) : null;
  if (e.button !== 0 || (modEl && !held && !taskOverMod(e.clientX, e.clientY, onMod))) return;
  // PB-64：按住任务框拖动整个范围
  const lab = e.target.closest('.range text'), tk = lab ? TASKS.find(x => x.id === lab.parentNode.dataset.task) : modEl ? taskOverMod(e.clientX, e.clientY, onMod) : taskBoxAt(e.clientX, e.clientY);
  if (tk || held) {
    const whole = held || (LIVE && canMove() ? tk : null), gg = [...$('ranges').children].find(g => g.dataset.task === (whole || tk).id);
    rdrag = { t: tk, gg, x0: e.clientX, y0: e.clientY, dx: 0, dy: 0, whole, at: whole && areaMods(whole).map(id => [id, byId[id].x, byId[id].y]) }; return;
  }
  sel = { x0: e.clientX, y0: e.clientY, x1: e.clientX, y1: e.clientY };
});
$('cv').addEventListener('auxclick', (e) => { if (e.button === 1) e.preventDefault(); });
function selRect() { return { x: Math.min(sel.x0, sel.x1), y: Math.min(sel.y0, sel.y1), w: Math.abs(sel.x1 - sel.x0), h: Math.abs(sel.y1 - sel.y0) }; }
// PBE-57-1：框住自身一半以上，或框的九成以上落在它里面，才算框中
function selHit() {
  const s = selRect(), r = cvr(), b = { x: (s.x - r.left - vx) / vs, y: (s.y - r.top - vy) / vs, w: s.w / vs, h: s.h / vs };
  const inside = (x, y, w, h) => { const a = Math.max(0, Math.min(b.x + b.w, x + w) - Math.max(b.x, x)) * Math.max(0, Math.min(b.y + b.h, y + h) - Math.max(b.y, y)); return a > 0 && (a >= w * h / 2 || a >= b.w * b.h * .9); };
  const hits = MODS.filter(m => m.kind !== 'entry' && inside(m.x, m.y, m.w || W, m.h || H));
  if (hits.length === 1 && hits[0].subs && !hits[0].folded && b.y > hits[0].y + 50) {   // PB-43-5：框只罩住某模块里的几个子模块
    const inner = hits[0].subs.filter(q => { const o = subObj(q.id); return inside(o.x, o.y, o.w, o.h); });
    if (inner.length && inner.length < hits[0].subs.length) return { ids: inner.map(q => q.id), subs: true };
  }
  return { ids: [...new Set(hits.map(m => m.id))], subs: false };
}
let hitIds = [];
function markHits(ids) {                                                // PBE-57-2：框中的描边变亮；表单开着时重画后保留
  hitIds = ids; const on = new Set(ids.map(id => byId[id] ? id : parentOf(id)));
  MODS.forEach(m => { if (m.el) m.el.classList.toggle('hit', mode === 'code' && on.has(m.id)); });
}
function selTip(e) {
  if (Math.max(selRect().w, selRect().h) < 5) return;
  const tip = $('dragTip'), can = canMove(), h = can ? selHit() : null;
  if (h) markHits(h.ids);
  tip.textContent = !can ? '切到代码模块的连线图里才能框选' : h.ids.length ? `${h.ids.length} 个${h.subs ? '子模块' : '模块'}，松手新建任务（Esc 取消）` : '还没框中模块（至少框住一半）';
  tip.style.display = 'block'; tip.style.left = (e.clientX + 18) + 'px'; tip.style.top = (e.clientY + 14) + 'px';
}
function stopSel() { sel = null; $('fxSel').setAttribute('display', 'none'); $('dragTip').style.display = 'none'; markHits(draftRange()); }
function selMods(b = selRect()) {
  const r = cvr(), w0 = (b.x - r.left - vx) / vs, h0 = (b.y - r.top - vy) / vs, w1 = w0 + b.w / vs, h1 = h0 + b.h / vs;
  return MODS.filter(m => m.kind !== 'entry' && m.x < w1 && m.x + (m.w || W) > w0 && m.y < h1 && m.y + (m.h || H) > h0);
}
function endSel() {
  const selPoint = [sel.x0,sel.y0], b = selRect(), hit = canMove() && Math.max(b.w, b.h) >= 5 ? selHit() : null; stopSel();
  if (Math.max(b.w, b.h) >= 5) { dragMoved = true; setTimeout(() => { dragMoved = false; }, 0); }   // 松手后的那次点击不算点模块
  if (Math.max(b.w,b.h) < 5) {
    pickArea(null);
    const el = document.elementFromPoint(selPoint[0], selPoint[1]);
    const label = el && el.closest('.range text');
    const t = label ? TASKS.find(x => x.id === label.parentNode.dataset.task) : taskBoxAt(...selPoint);
    if (t) focusTask(t);
    return;
  }
  if (Math.min(b.w,b.h) < Math.max(4,Math.min(12,12*vs))) return;
  if (!hit) return say('框选只在代码模块的连线图里有效');
  if (!hit.ids.length) return say('没有框中模块：至少要框住模块的一半');
  openNewTask(hit.ids);                                                 // PBE-56：填好范围，确认才发布
}
window.addEventListener('mousemove', (e) => {
  if (adrag) return dragAvatarMove(e);
  if (mdrag) {
    const dx = (e.clientX - mdrag.sx) / vs, dy = (e.clientY - mdrag.sy) / vs;
    if (Math.abs(dx) + Math.abs(dy) > 3 / vs) mdrag.moved = true;
    if (mdrag.moved && canMove()) placeMod(mdrag.m.id, mdrag.ox + dx, mdrag.oy + dy);
    else { mdrag.m.x = mdrag.ox + dx; mdrag.m.y = mdrag.oy + dy; mdrag.m.el.setAttribute('transform', `translate(${mdrag.m.x} ${mdrag.m.y})`); }
    layoutEdges(); renderRanges();
  } else if (pan) { vx = e.clientX - pan[0]; vy = e.clientY - pan[1]; applyView(); }
  else if (rdrag) {
    rdrag.dx = e.clientX - rdrag.x0; rdrag.dy = e.clientY - rdrag.y0;
    if (rdrag.whole) {                                                  // PBE-53：框和里面的模块一起走
      if (!rdrag.moved && Math.hypot(rdrag.dx, rdrag.dy) < 5) return;
      if (!rdrag.moved) { rdrag.moved = true; pickArea(rdrag.whole); }
      rdrag.at.forEach(([id, x, y]) => placeMod(id, x + rdrag.dx / vs, y + rdrag.dy / vs));
      layoutEdges(); renderRanges();
    } else if (rdrag.gg && mode === 'code') rdrag.gg.setAttribute('transform', `translate(${rdrag.dx / vs} ${rdrag.dy / vs})`);
  }
  else if (sel) {
    sel.x1 = e.clientX; sel.y1 = e.clientY; const b = selRect();
    const el = $('fxSel'); el.setAttribute('display', ''); el.setAttribute('x', b.x); el.setAttribute('y', b.y); el.setAttribute('width', b.w); el.setAttribute('height', b.h);
    selTip(e);
  }
});
function endRangeDrag() {
  const { t, gg, dx, dy, whole, moved } = rdrag; rdrag = null;
  if (moved) { dragMoved = true; setTimeout(() => { dragMoved = false; }, 0); return; }   // 松手后的那次点击不算点模块
  if (whole || Math.hypot(dx, dy) < 5) { if (gg) gg.removeAttribute('transform'); if (t) { if (canMove()) pickArea(t); focusTask(t); } return; }
  if (LIVE) { renderRanges(); return liveRO(); }
  if (mode !== 'code') { renderRanges(); return say('任务范围在「代码模块」模式下拖动（手册和 git 模式只看）'); }
  const bs = boxesC(t.range)[0];
  const b = { x: bs.x0 + dx + 18 * vs, y: bs.y0 + dy + 30 * vs, w: bs.x1 - bs.x0 - 36 * vs, h: bs.y1 - bs.y0 - 48 * vs };   // 去掉 boxFor 的留边，只算框里面
  const ids = [...new Set(selMods(b).map(m => m.id))];
  if (!ids.length) { renderRanges(); return say('松手处框不住任何模块，范围还原'); }
  const old = t.range.join(',');
  t.range = ids; t.src = 'manual';
  renderRanges(); renderTasks();
  if (old === ids.join(',')) return;
  const names = ids.map(i => byId[i] ? byId[i].name : i).join('、');
  toast(`${t.id} 的范围改为：${names}`);
  if (t.claimer && M[t.claimer] && t.claimer !== 'me') toAgent(M[t.claimer], `pb! range ${t.id} ${ids.join(',')}`);
}
window.addEventListener('mouseup', (e) => { if (adrag) return dragAvatarEnd(e); if (rdrag) return endRangeDrag(); if (sel) endSel(); if (mdrag) dragMoved = mdrag.moved; mdrag = null; pan = null; });

// ---------- 任务栏 ----------
const nm = (k) => (M[k] ? M[k].name : (k || '—'));
function renderTasks() {
  const box = $('tasks'); if (!box) return;
  box.querySelectorAll('.tgrp').forEach(el => el.remove());
  Object.keys(TASK_ST).forEach(st => {                                  // PBE-52-1：按状态分组
    const list = TASKS.filter(t => !t.unlisted && t.state === st); if (!list.length) return;
    const hd = document.createElement('button'), shut = !!GRP_SHUT[st];
    hd.type = 'button'; hd.className = 'tgrp ' + st; hd.textContent = `${shut ? '▸' : '▾'} ${TASK_ST[st]} ${list.length}`;
    hd.setAttribute('aria-expanded', String(!shut)); hd.onclick = () => { GRP_SHUT[st] = !shut; renderTasks(); };
    box.appendChild(hd); list.forEach(t => taskCard(box, t, shut));
  });
  $('slots').textContent = `并行 ${usedSlots()}/${SLOTS}`;
}
const GRP_SHUT = { verified: true };
// ---------- 新建任务的表单（PBE-56） ----------
const NT = { range: [], files: [], busy: false };
const draftRange = () => $('newTask').hidden ? [] : NT.range;
(() => {
  const f = $('newTask'), inp = document.createElement('input'), ta = document.createElement('textarea'), file = document.createElement('input');
  inp.type = 'text'; inp.maxLength = 100; inp.placeholder = '标题'; inp.setAttribute('aria-label', '任务标题');
  ta.maxLength = 500; ta.placeholder = '描述：为什么做、要改哪里、做到什么算完成'; ta.setAttribute('aria-label', '任务描述');
  file.type = 'file'; file.multiple = true; file.hidden = true; file.accept = 'image/*,.svg,video/mp4,video/webm,video/quicktime';
  const cnt = document.createElement('small'), rng = div('nrow'), fl = div('nrow'), end = div('nrow'), msg = document.createElement('small');
  msg.setAttribute('role', 'status');
  const btn = (t, fn, cls) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = t; b.className = cls || ''; b.onclick = fn; return b; };
  const go = btn('发布', () => submit(), 'go'), pick = btn('附件', () => file.click());
  end.append(go, btn('收起', () => show(false)), msg); f.append(inp, ta, cnt, rng, fl, end, file);
  const tell = (t, bad) => { msg.textContent = t || ''; msg.className = bad ? 'bad' : ''; };
  const count = () => { cnt.textContent = `${ta.value.length}/500${ta.value.trim().length < 50 ? ' · 建议至少 50 字' : ''}`; };
  function draw() {
    count(); rng.replaceChildren(div('', '范围：' + (NT.range.length ? '' : '不画（在图上拖框可以选）')));
    NT.range.forEach(id => { const b = btn(nameOf(id) + ' ✕', () => { NT.range = NT.range.filter(x => x !== id); draw(); }, 'chip'); b.setAttribute('aria-label', '去掉范围 ' + nameOf(id)); rng.appendChild(b); });
    fl.replaceChildren(pick); pick.disabled = NT.busy || NT.files.length >= 4;
    NT.files.forEach(x => { const b = btn(`${x.name} ✕`, () => { if (!NT.busy) { NT.files = NT.files.filter(y => y !== x); draw(); } }, 'chip'); b.title = x.name; fl.appendChild(b); });
    go.disabled = NT.busy; go.textContent = NT.busy ? '发布中…' : '发布'; markHits(draftRange());
  }
  function show(on) {
    if (on) { if (document.body.classList.contains('fold')) setFold(false); window.showPane('tasks'); }
    f.hidden = !on; $('btnNew').setAttribute('aria-expanded', String(on)); draw();
    if (on) inp.focus(); else $('btnNew').focus({ preventScroll: true });
  }
  window.openNewTask = (ids) => { if (NT.busy) return; if (ids) NT.range = ids; tell(''); show(true); };
  $('btnNew').onclick = () => f.hidden ? window.openNewTask() : show(false);
  ta.oninput = count;
  file.onchange = () => { const fs = [...file.files]; file.value = ''; tell(NT.files.length + fs.length > 4 ? '最多 4 个附件' : '', true); NT.files = NT.files.concat(fs).slice(0, 4); draw(); };
  f.onkeydown = (e) => {
    if (e.isComposing) return;                                          // 拼音还没选字时的回车不算
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); show(false); }
    else if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); submit(); }
    else if (e.key === 'Enter' && e.target === inp) { e.preventDefault(); ta.focus(); }
  };
  const WHY = { not_member: '你不在这个团队里', self_host: '组织启用了自主持协作，请用客户端发布', rate: '太频繁了，等一分钟再试', login: '登录过期了，请刷新页面', too_big: '附件超过 50 MB', too_long: '内容太长，少框几个模块',
    full_team: '团队的附件空间满了', bad_image: '附件的格式不支持', bad_file: '附件失效了，请重新选', invalid_range: '范围太多，少框几个模块' };
  async function submit() {                                             // 不用 <form>：演示页的沙箱不许提交表单
    if (NT.busy) return;
    const title = inp.value.trim(), desc = ta.value.trim();
    if (!title) { tell('先写标题', true); return inp.focus(); }
    const globs = LIVE ? window.PBGlobsOf(NT.range) : [];
    if (globs.length > 32) return tell(`范围有 ${globs.length} 段，最多 32 段，少框几个模块`, true);
    NT.busy = true; draw(); let id = null;
    try {
      const img = [], files = [];
      for (const [i, x] of NT.files.entries()) {
        const n = NT.files.length > 1 ? `${i + 1}/${NT.files.length} · ` : '';
        tell(`准备附件 ${n}`); const p = await window.PBChat.prep(x, t => tell(n + t));
        const r = await window.PBChat.upload(p.blob, p.thumb, k => tell(`上传附件 ${n}${Math.round(k * 100)}%`));
        if (!r || !r.hash) throw r && r.error || 'off';
        img.push(r.hash); files.push({ h: r.hash, w: 0, ht: 0, b: p.blob.size, k: p.blob.type, p: false });
      }
      if (LIVE) { const r = await window.PBPublishTask({ title, desc, range: globs, img }); if (!r.ok) throw r.error; id = r.task; }
      else { id = newId(); TASKS.unshift({ id, title, desc, files, state: 'pending', poster: 'me', range: NT.range.length ? NT.range : null, src: NT.range.length ? 'manual' : 'none' }); }
    } catch (err) { NT.busy = false; draw(); return tell(WHY[err] || (typeof err === 'string' && /[\u4e00-\u9fff]/.test(err) ? err : '没有发出去，稍后再试'), true); }
    NT.busy = false; NT.range = []; NT.files = []; inp.value = ta.value = ''; tell(''); show(false);
    renderTasks(); renderRanges(); toast(`已发布 ${id}：${title}`);
    for (let i = 0; i < 40; i++) {                                      // 实时大屏等快照带回来再展开
      const t = TASKS.find(q => q.id === id); if (t && t.el) { GRP_SHUT.pending = false; renderTasks(); focusTask(t); break; }
      await new Promise(r => setTimeout(r, 250));
    }
  }
  draw();
})();
function setTaskState(t, st) {                                           // PBE-52-4：只在演示页里用
  if (st === 'verified' || st === 'verifying') { const c = t.claimer; t.state = st; Object.values(M).filter(m => m.task === t.id).forEach(leaveTask); t.claimer = c; }   // PBE-52-3：形象离开区域
  t.state = st === 'claimed' && !t.claimer ? 'pending' : st;
  if (st === 'claimed' && t.claimer === 'me' && !M.me.task) { meRest(false); joinTask(M.me, t); }
  if (st === 'verified') { GRP_SHUT.verified = false; t.note = '演示：测试通过，已试用'; }
  renderTasks(); renderRanges(); if (mode === 'git') { drawBoard(); fitView(); }
  say(`${t.id}：${TASK_ST[t.state]}`);
}
function taskCard(box, t, shut, stay) {
    if (!t.el) { t.el = div('task'); t.el.dataset.id = t.id; t.el.onclick = e => { if (e.detail < 2) { t.el.classList.toggle('open'); if (t.files && t.files.length) taskCard(t.el.parentNode, t, false, true); } };
      t.el.ondblclick = () => toggleMyTask(t); }
    const c = t.el, open = c.classList.contains('open');
    c.replaceChildren();
    c.classList.toggle('shut', shut);
    c.appendChild(div('id', t.id));
    c.appendChild(div('ti', t.title));
    const rs = t.range ? '范围：' + viewIds(t.range).map(nameOf).join('、') + '（' + SRC[t.src] + '）' : '范围：未画';
    c.appendChild(div('st', TASK_ST[t.state] + (t.claimer ? ' · ' + (t.claimerName || nm(t.claimer)) : '') + ' · ' + rs));
    if (M.me.task === t.id) c.appendChild(div('st', t.claimer === 'me' ? '我已领取' : '我已加入'));
    c.appendChild(div('more', `描述：${t.desc}\n发布者：${t.posterName || nm(t.poster)}\n领取者：${t.claimer ? t.claimerName || nm(t.claimer) : '—'}${t.note ? '\n验证：' + t.note : ''}`));
    if (open && t.files && t.files.length && window.PBChat) {             // PBE-54：展开才加载
      const k = t.files.map(x => x.h).join();
      if (t.fk !== k) {
        t.fk = k; t.fel = div('tfiles');
        t.fel.onclick = t.fel.ondblclick = e => { if (e.target !== t.fel) e.stopPropagation(); };
        t.files.forEach(x => t.fel.appendChild(window.PBChat.media(x)));
      }
      c.appendChild(t.fel);
    }
    const acts = LIVE ? [] : t.state === 'verified' ? [['退回', 'pending']] : t.state === 'verifying' ? (t.claimer === 'me' ? [['充分验证', 'verified'], ['退回', 'claimed']] : []) : M.me.task === t.id && t.state === 'claimed' ? [['报完成', 'verifying']] : [];
    if (acts.length) {
      const row = div('tacts');
      acts.forEach(([txt, st]) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = txt; b.onclick = (e) => { e.stopPropagation(); if (st === 'pending') t.claimer = null; setTaskState(t, st); }; b.ondblclick = (e) => e.stopPropagation(); row.appendChild(b); });
      c.appendChild(row);
    }
    c.classList.toggle('ghost', t.state === 'claimed'); c.classList.toggle('open', open);
    if (!stay) box.appendChild(c);
}
const barPoint = () => { const r = $('tasks').getBoundingClientRect(); return [r.left + r.width * 0.72, r.top + 26]; };
const cardPoint = (t) => () => { const r = t.el.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };

// ---------- 轻量客户端消息（PB-40-4）：一行短格式 ----------
function toast(text, cls) {
  const t = div('toast ' + (cls || ''), text); $('toasts').prepend(t);
  setTimeout(() => t.classList.add('gone'), 6000); setTimeout(() => t.remove(), 6600);
}
const toAgent = (m, line) => toast(`→ ${m.name} 的轻量客户端：${line}`);
const fromAgent = (m, text) => toast(`← ${m.name} 的 agent：${text}`, 'in');

// ---------- 形象层 ----------
function initAvatar(m) {
  m.g = mk('g', {}, $('fxAv')); m.holder = mk('g', {}, m.g);
  m.bub = mk('g', { display: 'none' }, m.g);
  mk('rect', { x: 16, y: -38, width: 54, height: 17, rx: 8.5, class: 'bub', stroke: hue(m) }, m.bub);
  m.bubT = mk('text', { x: 43, y: -26.5, 'text-anchor': 'middle', class: 'bubt' }, m.bub);
  m.nameT = mk('text', { x: 0, y: 30, 'text-anchor': 'middle', class: 'avname' }, m.g); m.nameT.textContent = m === M.me ? '我' : m.name;   // PB-52-6
  m.tag = mk('text', { x: 0, y: 42, 'text-anchor': 'middle', class: 'avtag' }, m.g);
  m.line = mk('path', { class: 'tline', stroke: hue(m), display: 'none' }, $('fxLines'));
}
Object.values(M).forEach(initAvatar);
// ----2026-12-18 17:39 休息区只定位形象，姓名随形象绘制一次 BH-10s
function ensureSlot(m) {
  if (m.slot) return;
  m.slot = div('m');
  m.slotAv = div('av');
  m.slot.appendChild(m.slotAv);
  $('restRow').appendChild(m.slot);
}
// ----2026-12-18 17:39 休息区只定位形象，姓名随形象绘制一次 BH-10e
function dropSlot(m) { if (m.slot) { m.slot.remove(); m.slot = null; } }
Object.values(M).forEach(m => { if (m.state === 'rest') ensureSlot(m); });

// 锚点：形象跟随的目标点；锚点本身按原来的速度移动，形象用弹簧加阻尼跟随锚点（PB-39）
function moveAnchor(m, tx, ty, dt, sp) {
  const dx = tx - m.ax, dy = ty - m.ay, d = Math.hypot(dx, dy);
  if (d < 0.01) return 0;
  const step = Math.min(d, sp * dt, Math.max(d * Math.min(1, dt * 1.5), 15 * dt));
  m.ax += dx / d * step; m.ay += dy / d * step; return d - step;
}
let docked = false;
function dockRest(side) {
  docked = !!side;
  $('board').classList.toggle('docked', docked);
  $('restOpen').style.left = side === 'left' ? '0' : 'auto';
  $('restOpen').style.right = side === 'right' ? '0' : 'auto';
  $('restOpen').textContent = side === 'right' ? '« 休息区' : '休息区 »';
  for (const m of Object.values(M)) if (m.state === 'rest') m.arrive = true;
}
document.querySelectorAll('[data-dock]').forEach(b => b.onclick = () => dockRest(b.dataset.dock));
$('restOpen').onclick = () => dockRest(null);
const inBoxState = (m) => m.state === 'box' || m.state === 'pendbox' || m.state === 'squeezed';
function orbitGoal(m, mod, t) {
  const B = boxOf(mod), mw = B.w || W, mh = B.h || H, [cx, cy] = w2c(B.x + mw / 2, B.y + mh / 2), a = t * 0.22 + m.ph;
  return [cx + Math.cos(a) * (mw / 2 * vs + 26), cy + Math.sin(a) * (mh / 2 * vs + 24), 120];
}
function freeGoal(m, t) {
  if (m.state === 'rest') { const s = m.slotAv.getBoundingClientRect(); return [s.left + s.width / 2, s.top + s.height / 2, 150]; }
  if (mode === 'git' && !m.tow) {
    const node = byId['wip-' + m.k];
    if (node) {
      const [x,y] = w2c(gitBounds.x+gitBounds.width,node.y+12);
      return [x + (vs < .3 ? 18 : 36), y, 250];
    }
    const r = cvr();
    const i = Object.values(M).filter(a => a.state !== 'rest' && !byId['wip-'+a.k]).indexOf(m);
    return [r.left + 55 + (i*93) % Math.max(120,r.width-100) + Math.sin(t*.4+m.ph)*10, r.bottom-95, 150];
  }
  if (m.state === 'orbit') {
    const mod = viewMod(m); if (!mod) { m.state = 'wander'; return [m.ax, m.ay, 40]; }
    return orbitGoal(m, mod, t);
  }
  if (inBoxState(m)) {
    const tk = TASKS.find(x => x.id === m.task);
    if (!tk || !tk.range) { m.state = 'wander'; return [m.ax, m.ay, 40]; }
    const only = m.state === 'box' && oneMod(tk) && byId[mode === 'manual' ? viewIds(tk.range)[0] : parentOf(tk.range[0])];   // PBE-58-2：没有框，绕着模块
    if (only) return orbitGoal(m, only, t);
    const b = boxC(tk.range);
    if (m.state === 'pendbox') return [b.x0 - 24, lerp(b.y0, b.y1, 0.5), 150];          // 待确认：停在框边
    if (m.state === 'squeezed') return [b.x1 + 30, lerp(b.y0, b.y1, 0.5) + Math.sin(t) * 6, 150];   // 被挤出框外等空位
    const near = m.wt && Math.hypot(m.wt[0] - m.ax, m.wt[1] - m.ay) < 6;
    const inside = m.wt && m.wt[0] > b.x0 + 16 && m.wt[0] < b.x1 - 16 && m.wt[1] > b.y0 + 30 && m.wt[1] < b.y1 - 16;
    if (!inside || near || t > m.wn) { m.wt = [lerp(b.x0 + 26, b.x1 - 26, Math.random()), lerp(b.y0 + 42, b.y1 - 24, Math.random())]; m.wn = t + 2 + Math.random() * 3; }
    return [m.wt[0], m.wt[1], inside ? 30 : 150];
  }
  if (m.tow) { const o = m.tow; return [o.x - 56, o.y - 34, 600]; }   // 拖别人时，我的形象靠过去发牵引光束
  // ----2026-12-19 10:35 空闲形象在模块上乱飘，挡住内容 PBE-42s
  // 游荡：只在画布四周的边带里、避开模块和休息区；目标存屏幕坐标
  const r = cvr();
  const near = m.ww && Math.hypot(m.ww[0] - m.ax, m.ww[1] - m.ay) < 6;
  if (!m.ww || near || t > m.wn || m.ww.length !== 3) { m.ww = edgeSpot(r); m.wn = t + 3 + Math.random() * 4; }
  return [m.ww[0], m.ww[1], 40];
}
function edgeSpot(r) {
  const band = 90, top = r.top + 64, bot = r.bottom - 40, L = r.left + 14, R = r.right - 14;
  const boxes = MODS.filter(x => x.kind !== 'entry' && x.x != null).map(boxOf).map(x => { const [a, b] = w2c(x.x, x.y), [c, d] = w2c(x.x + (x.w || W), x.y + (x.h || H)); return [a - 24, b - 24, c + 24, d + 24]; });
  if (altOn() && window.ALT_BOX) { const A = window.ALT_BOX, [a, b] = w2c(A.x0, A.y0), [c, d] = w2c(A.x1, A.y1); boxes.push([a, b, c, d]); }
  const rest = document.querySelector('.rest, #rest, .lounge'); if (rest) { const q = rest.getBoundingClientRect(); boxes.push([q.left - 10, q.top - 10, q.right + 10, q.bottom + 10]); }
  const free = (x, y) => !boxes.some(([a, b, c, d]) => x > a && x < c && y > b && y < d);
  let best = null;
  for (let i = 0; i < 16; i++) {
    const side = Math.floor(Math.random() * 4), u = Math.random(), v = Math.random() * band;
    const p = side === 0 ? [L + u * (R - L), top + v] : side === 1 ? [R - v, top + u * (bot - top)] : side === 2 ? [L + u * (R - L), bot - v] : [L + v, top + u * (bot - top)];
    if (free(p[0], p[1])) return [p[0], p[1], 1];
    if (!best) best = p;
  }
  return [best[0], best[1], 1];                                       // 四周都被占了：停在边上
}
// ----2026-12-19 10:35 空闲形象在模块上乱飘 PBE-42e
function drawRect(a, e, m) {
  const r = $('fxDraw');
  r.setAttribute('x', Math.min(a[0], e[0])); r.setAttribute('y', Math.min(a[1], e[1]));
  r.setAttribute('width', Math.abs(e[0] - a[0])); r.setAttribute('height', Math.abs(e[1] - a[1]));
  r.setAttribute('stroke', hue(m)); r.setAttribute('display', '');
}
function runScript(m, t, dt) {
  const s = m.script[0];
  if (!s) return false;
  if (s.fly) { const [tx, ty] = s.fly(); const left = moveAnchor(m, tx, ty, dt, reduce ? 1e7 : 280); if (left < 3 && Math.hypot(m.x - tx, m.y - ty) < 8) m.script.shift(); return true; }
  if (s.draw) {
    if (s.t0 == null) { s.t0 = t; const b = boxC(s.mods); s.a = [b.x0, b.y0]; s.b = [b.x1, b.y1]; m.nobob = true; }
    const u = reduce ? 1 : Math.min(1, (t - s.t0) / 1.3), e = u < .5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
    m.ax = m.x = lerp(s.a[0], s.b[0], e); m.ay = m.y = lerp(s.a[1], s.b[1], e); m.vx = m.vy = 0;   // 眼点就是笔尖
    drawRect(s.a, [m.x, m.y], m);
    if (u >= 1) {
      $('fxDraw').setAttribute('display', 'none'); m.nobob = false;
      s.task.range = s.mods.slice(); s.task.src = s.src;
      if (!TASKS.includes(s.task)) { s.task.unlisted = true; TASKS.unshift(s.task); }
      renderRanges(); renderTasks(); m.script.shift();
    }
    return true;
  }
  if (s.spit) {
    const tk = s.spit;
    if (s.t0 == null) {
      s.t0 = t; tk.unlisted = false;
      if (!TASKS.includes(tk)) TASKS.unshift(tk);
      renderTasks(); $('tasks').prepend(tk.el); tk.el.classList.add('new');
      const rc = tk.el.getBoundingClientRect(); s.to = [rc.left + rc.width / 2, rc.top + rc.height / 2]; s.from = [m.x, m.y];
      s.bg = mk('g', {}, $('fxBub'));
      mk('rect', { x: -32, y: -10, width: 64, height: 20, rx: 10, class: 'bub', stroke: hue(m) }, s.bg);
      mk('text', { y: 3.5, 'text-anchor': 'middle', class: 'bubt' }, s.bg).textContent = tk.id;
    }
    const u = reduce ? 1 : Math.min(1, (t - s.t0) / 0.75), e = 1 - Math.pow(1 - u, 3);
    s.bg.setAttribute('transform', `translate(${lerp(s.from[0], s.to[0], e)} ${lerp(s.from[1], s.to[1], e) - Math.sin(u * Math.PI) * 36}) scale(${0.5 + 0.5 * e})`);
    if (u >= 1) { s.bg.remove(); tk.el.classList.remove('new'); m.script.shift(); }
    return true;
  }
  if (s.call) { s.call(); m.script.shift(); return true; }
  if (s.wait) { if (s.t0 == null) s.t0 = t; if (t - s.t0 >= s.wait) m.script.shift(); return true; }
  m.script.shift(); return true;
}

// ---------- 拖动形象来分配任务（PB-40） ----------
let adrag = null;
function avatarAt(x, y) {
  let best = null, bd = 1e9;
  Object.values(M).forEach(m => { const d = Math.hypot(m.x - x, m.y - y), lim = Math.max(5,22 * (m.sc || 1)); if (d < lim && d < bd && !m.script.length && !m.hidden) { bd = d; best = m; } });
  return best;
}
// ----2026-12-19 01:55 重叠的大框也能点到；缩小时任务优先于模块 PB-58-5s
const TASK_FIRST_AT = 0.4;   // 缩到这个倍数以下，点框里的模块也算选任务
function taskPick(x, y) {
  if (mode === 'git') return null;
  const pad = Math.max(3, Math.min(8, 5 * vs)), band = Math.max(6, Math.min(12, 12 * vs));
  let edge = null, ed = Infinity, inner = null, area = Infinity;
  for (const el of $('ranges').querySelectorAll('.range rect')) {
    const b = el.getBoundingClientRect();
    if (x < b.left-pad || x > b.right+pad || y < b.top-pad || y > b.bottom+pad) continue;
    const t = TASKS.find(q => q.id === el.parentNode.dataset.task);
    const d = Math.min(Math.abs(x - b.left), Math.abs(x - b.right), Math.abs(y - b.top), Math.abs(y - b.bottom));
    if (d <= band && d < ed) { ed = d; edge = t; }
    if (b.width*b.height < area) { area = b.width*b.height; inner = t; }
  }
  return edge ? { t: edge, edge: true } : inner ? { t: inner, edge: false } : null;
}
function taskBoxAt(x, y) { const p = taskPick(x, y); return p && p.t; }
// 点在模块上时：放大看时模块赢；缩到 TASK_FIRST_AT 以下任务赢，先选范围里含这个模块的任务（范围最小的）
function taskOverMod(x, y, m) {
  if (vs >= TASK_FIRST_AT || mode === 'git') return null;
  const own = TASKS.filter(t => t.range && areaShown(t) && m && rangeHas(t, m.id)).sort((a, b) => a.range.length - b.range.length);
  return own[0] || taskBoxAt(x, y);
}
// ----2026-12-19 01:55 重叠的大框也能点到；缩小时任务优先于模块 PB-58-5e
const restEl = () => docked ? $('restOpen') : document.querySelector('.rest');
const inRest = (x, y) => { const r = restEl().getBoundingClientRect(); return x > r.left && x < r.right && y > r.top && y < r.bottom; };
// 拖形象时的落点：落在模块上先找只含它的任务，再看任务框（PBE-58-2）
function dropTask(x, y) {
  const t = taskBoxAt(x, y); if (mode !== 'code' || altOn()) return t;
  const [a, b] = c2w(x, y), q = MODS.find(o => o.kind !== 'entry' && a > o.x && a < o.x + (o.w || W) && b > o.y && b < o.y + (o.h || H));
  return q && TASKS.find(o => taskShown(o) && o.state !== 'verifying' && oneMod(o) && parentOf(o.range[0]) === q.id) || t;
}
function previewText(m, x, y) {
  const tk = dropTask(x, y), self = m === M.me;
  if (inRest(x, y)) return self && m.state !== 'rest' ? '我去休息' : '松手取消';
  if (self && m.state === 'rest') return !LIVE && tk ? `我结束休息，进入 ${tk.id}` : '我结束休息';
  if (m.state === 'rest') return tk ? `提醒 ${m.name} 上线，上线后接手 ${tk.id}` : `提醒 ${m.name} 上线`;
  if (tk) return self ? (tk.state === 'pending' ? `我来领取 ${tk.id}` : `我加入 ${tk.id}`) : `指派给 ${m.name}：${tk.id}`;
  return self ? (m.task ? `我退出 ${m.task}` : '放回协作板') : (m.task ? `请 ${m.name} 退出 ${m.task}` : `${m.name} 当前没有任务`);
}
window.addEventListener('mousedown', (e) => {
  if (!document.body.classList.contains('bm') || document.body.classList.contains('ex') || e.button !== 0) return;
  if (e.target.closest('#taskbar,header,button,.range text,.gnode,.panel')) return;
  const m = avatarAt(e.clientX, e.clientY); if (!m) return;
  e.preventDefault(); e.stopPropagation();
  adrag = { m, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, was: m.state };
  m.dragging = true; if (m !== M.me && M.me.state === 'wander' && !M.me.script.length) M.me.tow = m;
  $('dragTip').style.display = 'block';
}, true);
function dragAvatarMove(e) {
  const m = adrag.m; adrag.x = e.clientX; adrag.y = e.clientY;
  m.x = m.ax = e.clientX; m.y = m.ay = e.clientY; m.vx = m.vy = 0;
  const tip = $('dragTip'); tip.textContent = previewText(m, e.clientX, e.clientY) + '（Esc 取消）';
  restEl().classList.toggle('over', m === M.me && inRest(e.clientX, e.clientY));
  tip.style.left = (e.clientX + 18) + 'px'; tip.style.top = (e.clientY + 14) + 'px';
}
function endDrag() { if (!adrag) return; restEl().classList.remove('over'); adrag.m.dragging = false; M.me.tow = null; $('dragTip').style.display = 'none'; const a = adrag; adrag = null; return a; }
addEventListener('keydown', (e) => { if (e.key === 'Escape' && sel) { stopSel(); say('已取消框选'); } else if (e.key === 'Escape' && adrag) { const m = adrag.m; endDrag(); m.arrive = true; say('已取消'); } else if (e.key === 'Escape' && picked) pickArea(null); });
function leaveTask(m) {
  const tk = TASKS.find(x => x.id === m.task);
  if (tk && tk.claimer === m.k) {
    const next = Object.values(M).filter(x => x !== m && x.task === tk.id && x.state === 'box')
      .sort((a,b) => a.joinedAt - b.joinedAt)[0];
    if (tk.state === 'claimed' && !next) tk.state = 'pending'; tk.claimer = next ? next.k : null; tk.busy = false;
    if (next) next.carry = tk;
  }
  m.task = null; m.carry = null; m.state = 'wander'; m.ww = null; renderTasks(); renderRanges();
  fillSlots();
}
// 有人退出、空出位子：被挤在框外等空位的人自动进框
function fillSlots() {
  Object.values(M).filter(x => x.state === 'squeezed').forEach(x => {
    if (usedSlots() >= SLOTS) return;
    const tk = TASKS.find(y => y.id === x.task); x.tagText = '';
    if (tk) { toAgent(x, `pb! slot task=${tk.id}`); joinTask(x, tk); } else { x.state = 'wander'; x.task = null; }
  });
}
function joinTask(m, tk) {
  m.joinedAt = performance.now();
  if (m.task && m.task !== tk.id) leaveTask(m);
  if (tk.state === 'pending') { tk.state = 'claimed'; tk.claimer = m.k; m.carry = tk; }
  else if (!tk.claimer) { tk.claimer = m.k; m.carry = tk; }
  m.task = tk.id; m.state = 'box'; m.wt = null; renderTasks(); renderRanges();
}
// PBE-55：自己进出休息区
function meRest(on) {
  const m = M.me; if (on === (m.state === 'rest')) return;
  if (on) { if (!LIVE && m.task) leaveTask(m); ensureSlot(m); m.state = 'rest'; m.offline = true; m.tagText = '去休息了'; }
  else { dropSlot(m); m.state = 'wander'; m.ww = null; m.offline = false; m.tagText = ''; }
  m.arrive = true; renderTasks();
}
async function setMyRest(on) {
  if (on === (M.me.state === 'rest')) { M.me.arrive = true; return; }
  meRest(on); say(on ? '你在休息，全队都看得到；拖出来就结束' : '休息结束');
  if (!LIVE) return;
  const r = await window.PBSetRest(on);
  if (!r.ok) { meRest(!on); say('没有存上，稍后再试'); }
}
function dragAvatarEnd(e) {
  const a = endDrag(); const m = a.m, x = e.clientX, y = e.clientY, tk = dropTask(x, y);
  if (m === M.me && Math.hypot(x - a.x0, y - a.y0) >= 5) {
    if (inRest(x, y)) return setMyRest(true);
    if (m.state === 'rest') { setMyRest(false); if (LIVE || !tk) return; }
  }
  if (LIVE) { m.arrive = true; return m === M.me ? undefined : liveRO(); }
  if (inRest(x, y)) return;
  if (m.state === 'rest') {                       // 提醒上线；拖进框 = 上线后接手
    toAgent(m, tk ? `pb! wake from=我 task=${tk.id}` : 'pb! wake from=我');
    if (tk) { dropSlot(m); m.task = tk.id; m.state = 'box'; m.offline = true; m.wt = null; }
    setTimeout(() => comeOnline(m), 5000);
    return;
  }
  if (m === M.me) {
    if (tk) { if (tk.claimer && tk.claimer !== 'me') toAgent(M[tk.claimer], `pb! join ${tk.id} from=我`); joinTask(m, tk); say(`我进入 ${tk.id}`); }
    else if (m.task) { const id = m.task; leaveTask(m); say(`我退出 ${id}`); }
    return;
  }
  if (tk) {
    toAgent(m, `pb! assign ${tk.id} from=我`);
    const prev = m.state; m.pendTask = tk.id; m.state = 'pendbox'; m.task = tk.id; m.tagText = '待确认';
    setTimeout(() => { m.tagText = ''; fromAgent(m, '接受'); joinTask(m, tk); }, 3000);
    m.prevState = prev;
  } else if (m.task) {
    const id = m.task; toAgent(m, `pb! leave ${id} from=我`);
    m.tagText = '待确认';
    setTimeout(() => { m.tagText = ''; fromAgent(m, '已退出'); leaveTask(m); }, 2500);
  } else say(`${m.name} 当前没有任务`);
}
function comeOnline(m) {
  fromAgent(m, '已上线');
  m.offline = false;
  if (inBoxState(m) && usedSlots() > SLOTS) { m.state = 'squeezed'; m.tagText = '等空位'; toAgent(m, `pb! full task=${m.task}`); }   // 空位满了：挤出范围框
  else if (inBoxState(m)) { const tk = TASKS.find(x => x.id === m.task); if (tk) joinTask(m, tk); }
  else if (m.state === 'rest') { dropSlot(m); m.arrive = true; m.state = 'wander'; m.ww = null; }
  renderTasks();
}

// ---------- 演示按钮 ----------
const freeWanderer = () => Object.values(M).find(m => m.state === 'wander' && !m.script.length && m !== M.me && !m.dragging);
const newId = () => 'pb-' + Math.floor(Math.random() * 65536).toString(16).padStart(4, '0');
const TITLES = [['THA3 图源接入 live 链', '把 THA3 也接进 THA4 的 live 场景链', ['tha3', 'ui']], ['蒸馏进度条', '训练与蒸馏界面显示剩余时间', ['train', 'ui']], ['部署脚本校验权重哈希', 'DEPLOY 安装后核对五个教师权重', ['pkg', 'poser']]];
let ti = 0;
$('btnPostR').onclick = () => {
  if (mode === 'git') return say('git 树模式不画范围，请切回代码模块或手册条目模式');
  window.showPane('tasks');
  const m = freeWanderer(); if (!m) return say('没有空闲的游荡成员');
  const [title, desc, guess] = TITLES[ti++ % TITLES.length];
  const tk = { id: newId(), title, desc, state: 'pending', poster: m.k, range: null, src: 'none', guess };
  m.script = [{ fly: () => { const b = boxC(guess); return [b.x0, b.y0]; } }, { draw: true, mods: guess, task: tk, src: 'auto' }, { fly: barPoint }, { spit: tk }, { wait: .3 }];
  say(`${m.name}：用眼点拉框 → 飞到任务栏吐出任务`);
};
$('btnPost').onclick = () => {
  window.showPane('tasks');
  const m = freeWanderer(); if (!m) return say('没有空闲的游荡成员');
  const tk = { id: newId(), title: '整理 README 措辞', desc: '「源码公开」措辞统一', state: 'pending', poster: m.k, range: null, src: 'none', guess: ['launch'] };
  m.script = [{ fly: barPoint }, { spit: tk }, { wait: .3 }];
  say(`${m.name}：不画范围，直接飞去吐出任务`);
};
$('btnClaim').onclick = () => {
  if (mode === 'git') return say('git 树模式不画范围，请切回代码模块或手册条目模式');
  window.showPane('tasks');
  const tk = TASKS.find(x => x.state === 'pending' && !x.unlisted && !x.busy); if (!tk) return say('任务板上没有未领取的任务');
  const m = freeWanderer(); if (!m) return say('没有空闲的游荡成员');
  tk.busy = true;
  m.script = [{ fly: cardPoint(tk) }, { wait: .25 }, { call: () => { tk.state = 'claimed'; tk.claimer = m.k; m.task = tk.id; m.carry = tk; m.mod = (tk.range || tk.guess)[0]; renderTasks(); renderRanges(); } }];
  if (tk.range) m.script.push({ fly: () => { const b = boxC(tk.range); return [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2]; } }, { call: () => { m.state = 'box'; } });
  else m.script.push({ fly: () => { const b = boxC(tk.guess); return [b.x0, b.y0]; } }, { draw: true, mods: tk.guess, task: tk, src: 'claimed' }, { call: () => { m.state = 'box'; } });
  say(`${m.name}：拖走 ${tk.id}${tk.range ? '，飞进范围框' : '，评估后补画范围'}`);
};
$('btnIdle').onclick = () => {
  const m = Object.values(M).find(x => !x.script.length && (x.state === 'orbit' || x.state === 'wander') && !x.carry && x !== M.me); if (!m) return say('没有可以进入休息的成员');
  ensureSlot(m); m.arrive = true; m.state = 'rest'; m.offline = true; renderTasks(); say(`${m.name}：30 分钟无行动，进入休息区`);
};
$('btnWake').onclick = () => {
  const m = Object.values(M).find(x => x.state === 'rest' && x !== M.me); if (!m) return say('休息区没有人');
  comeOnline(m); say(`${m.name}：上线，开始游荡`);
};
// ----2026-12-19 11:05 顶栏按钮按关系分组 PBE-45s
// 模式按钮后面跟着只属于当前模式的控件：git 树 →「转到最新」；代码模块 →「视图」分段 +「显示全部连线」（只在连线图）+「线」分段（有运行时数据）
const mkBtn = (id, t) => { const b = document.createElement('button'); b.id = id; b.textContent = t; return b; };
const mkSeg = (label, btns) => { const g = document.createElement('span'); g.className = 'seg'; const l = document.createElement('i'); l.textContent = label; g.append(l, ...btns); return g; };
const latestBtn = mkBtn('btnLatest', '转到最新'); latestBtn.style.display = 'none'; latestBtn.onclick = gotoLatest;
const graphBtn = mkBtn('btnGraph', '连线图'), mxBtn = mkBtn('btnMatrix', '依赖矩阵'), chordBtn = mkBtn('btnChord', '环形弦图');
const allBtn = mkBtn('btnAllEdges', '显示全部连线'), staticBtn = mkBtn('btnLineStatic', '静态引用'), lineBtn = mkBtn('btnLines', '运行时');
const viewSeg = mkSeg('视图', [graphBtn, mxBtn, chordBtn]), lineSeg = mkSeg('线', [staticBtn, lineBtn]);
const modeGrp = document.createElement('span'); modeGrp.className = 'modegrp';
const modeBtn = $('btnMode'); modeBtn.replaceWith(modeGrp); modeGrp.append(modeBtn, latestBtn, viewSeg, allBtn, lineSeg);
function setView(v) { codeView = v; $('panel').classList.remove('on'); focusId = null; drawBoard(); fitView(); edgeBtns();
  Object.values(M).forEach(m => { m.wt = null; m.ww = null; if (!m.dragging && !m.script.length) m.arrive = true; }); }
graphBtn.onclick = () => setView('graph'); mxBtn.onclick = () => setView(codeView === 'matrix' ? 'graph' : 'matrix'); chordBtn.onclick = () => setView(codeView === 'chord' ? 'graph' : 'chord');
const setLines = (m) => { useLines(m); say(lineMode === 'runtime' ? '运行时：线宽 = 调用次数，越亮 = 最近越活跃' : '静态引用：线宽 = 代码里的引用数'); drawBoard(); edgeBtns(); };
staticBtn.onclick = () => setLines('static'); lineBtn.onclick = () => setLines('runtime');
allBtn.onclick = () => { const on = document.body.classList.toggle('alledges'); allBtn.classList.toggle('on', on); };
function edgeBtns() {
  const code = mode === 'code', has = code && STATIC_EDGES.concat(PROBE_EDGES).some(e => e.n);
  latestBtn.style.display = mode === 'git' ? '' : 'none';
  viewSeg.style.display = has ? '' : 'none'; allBtn.style.display = has && codeView === 'graph' ? '' : 'none';
  lineSeg.style.display = code && PROBE_EDGES.length ? '' : 'none';
  [[graphBtn, 'graph'], [mxBtn, 'matrix'], [chordBtn, 'chord']].forEach(([b, v]) => b.classList.toggle('on', codeView === v));
  staticBtn.classList.toggle('on', lineMode === 'static'); lineBtn.classList.toggle('on', lineMode === 'runtime');
}
edgeBtns();
// ----2026-12-19 11:05 顶栏按钮按关系分组 PBE-45e
$('btnMode').onclick = () => {
  mode = LIVE && !DOC_COLS.length && mode!=='manual' ? { code: 'git', git: 'code' }[mode] : { code: 'manual', manual: 'git', git: 'code' }[mode];
  $('btnMode').textContent = { code: '代码模块模式', manual: LIVE?'手册文件模式':'手册条目模式', git: 'git 树模式' }[mode];
  $('lg1').textContent = { code: '代码接口', manual: '条目引用', git: '提交 / 虚线 = 机器影子链 wip' }[mode];
  $('panel').classList.remove('on'); focusId = null; codeView = 'graph'; drawBoard(); renderTasks(); fitView();
  edgeBtns();
  Object.values(M).forEach(m => { m.wt = null; m.ww = null; if (!m.dragging && !m.script.length) m.arrive = true; });
  prevView = [vx, vy, vs];
  say({ code: '代码模块模式：手册不在这里显示，默认是所有范围的共同部分', manual: '手册条目模式：横排列出手册，点条目展开', git: 'git 树模式：点提交看 diff；这个模式不画范围' }[mode]);
};


// ----2026-12-18 17:43 避免切换滞后、文字遮挡和选中错位 BH-11e
// ---------- 好友（PB-46） ----------
if (!LIVE) {
  const FR = [['Nora', '在线'], ['Kai', '休息中'], ['老周', '离线'], ['Ivy', '离线']];
  const p = $('p-friends');
  p.appendChild(div('ph', '好友'));
  p.appendChild(div('note', '当前团队：quibit（一个项目一个团队）。从好友里选人，生成只有他能用的邀请码。'));
  FR.forEach(([n, s]) => {
    const r = div('row'); r.appendChild(div('', n)); const sm = document.createElement('small'); sm.textContent = s; r.appendChild(sm);
    const b = document.createElement('button'); b.textContent = '邀请进团队'; b.style.marginTop = '4px';
    b.onclick = (ev) => { ev.stopPropagation(); const code = 'INV-' + Math.random().toString(36).slice(2, 8).toUpperCase(); sm.textContent = `${s} · 定向邀请码 ${code}（仅限 ${n}，24 小时内有效）`; };
    r.appendChild(b); p.appendChild(r);
  });
}

// ---------- 初始化 ----------
// ----2026-12-19 00:01 后续快照也更新模块、手册和 Git 树 BH-80s
function updateLiveModules(mods, edges, docs, probe) {
  STATIC_EDGES.length = 0; STATIC_EDGES.push(...(edges || [])); PROBE_EDGES.length = 0; PROBE_EDGES.push(...(probe || []));
  CODE_MODS.length=0;
  for(const key of Object.keys(CODE_BY)) delete CODE_BY[key];
  for(const key of Object.keys(SUB_BY)) delete SUB_BY[key];
  mods.forEach((m,i)=>{
    const node={...m, files:[m.root,m.files]};
    prepareCodeModule(node,i);
    CODE_MODS.push(node); CODE_BY[m.id]=node;
  });
  CODE_EDGES.length=0; (edges||[]).forEach(e=>{ if(CODE_BY[e.a]&&CODE_BY[e.b]) CODE_EDGES.push(e); });   // PBE-29
  const ok = (e) => CODE_BY[e.a] && CODE_BY[e.b];
  STATIC_EDGES.splice(0, STATIC_EDGES.length, ...STATIC_EDGES.filter(ok)); PROBE_EDGES.splice(0, PROBE_EDGES.length, ...PROBE_EDGES.filter(ok));
  autoLayout(CODE_MODS,CODE_EDGES); keepMoved();
  if (lineMode === 'runtime') useLines('runtime');                   // PBE-44：排版按静态引用，画线按当前模式
  try { edgeBtns(); } catch (err) {}   // PBE-41：按钮在载入后才建好
  const old={...ENTRY};
  DOC_COLS.length=0; MAN_EDGES.length=0;
  for(const map of [ENTRY,CODE2DOC])for(const key of Object.keys(map))delete map[key];
  // PBE-30：一份手册一列、列里是条目；手册模块对应到它下面的第一份手册
  ((docs&&docs.cols)||[]).forEach(c=>{
    const col={id:c.id,name:c.name,kind:'col',hue:Math.round((195+DOC_COLS.length*137.508)%360),i:DOC_COLS.length};
    col.items=c.items.map((e,i)=>{ const id=col.id+':'+e.eid+':'+i;
      return ENTRY[id]={id,eid:e.eid,col:col.id,title:e.title,body:e.body,level:e.level,whole:e.whole,open:old[id]?.open||false,kind:'entry'}; });
    DOC_COLS.push(col);
    const mod=mods.find(m=>m.kind==='doc'&&c.path&&(m.prefixes||[m.root]).some(r=>c.path.startsWith(r)));
    if(mod&&!CODE2DOC[mod.id])CODE2DOC[mod.id]=col.id;
  });
  ((docs&&docs.edges)||[]).forEach(e=>MAN_EDGES.push(e));
}
// ----2026-12-19 00:01 后续快照也更新模块、手册和 Git 树 BH-80e
// ----2026-12-20 20:40 按住鼠标时轮询不重画，松开再补画；按下和松开落在不同元素上浏览器就不发 click/dblclick PBE-27-5s
let pressing = false; const held = new Map();
const later = (fn) => (...a) => { if (!pressing) return fn(...a); held.delete(fn); held.set(fn, a); };
addEventListener('pointerdown', () => { pressing = true; }, true);
['pointerup', 'pointercancel'].forEach(t => addEventListener(t, () => { pressing = false; if (held.size) setTimeout(() => { if (pressing) return; const q = [...held]; held.clear(); q.forEach(([fn, a]) => fn(...a)); }); }, true));
// ----2026-12-20 20:40 按住鼠标时轮询不重画，松开再补画 PBE-27-5e
if (LIVE) window.PBLiveHooks = { subRangeOf, subPath: (id) => { const r = SUB_BY[id]; return r ? { mod: r.m.id, dir: r.s.name.endsWith('/') ? (r.m.files[0] || '') + r.s.name : '' } : null; }, updateLiveModules, fitView, M, TASKS, addMember, initAvatar, renderTasks, renderRanges: later(renderRanges), drawBoard: later(drawBoard), ensureSlot, dropSlot, meRest, joinTask, leaveTask, toast, say, get mode() { return mode; } };
drawBoard(); renderTasks();
fitView();
window.addEventListener('resize', () => { if (document.body.classList.contains('bm')) fitView(); });
{ let wasP = portrait();                                              // PBE-47：跨过横竖屏界线时重画 git 树和手册
  window.addEventListener('resize', () => { const p = portrait(); if (p === wasP) return; wasP = p;
    MOVED.clear();
    if (mode === 'code') autoLayout(CODE_MODS, CODE_EDGES, p);          // PBE-50：代码模块图也跟着横竖重排
    drawBoard(); fitView(); }); }
Object.values(M).forEach(m => { const g = freeGoal(m, 0); m.x = m.ax = g[0]; m.y = m.ay = g[1]; });

// ---------- 个人形象编辑 ----------
const symInputs = [];
for (let i = 0; i < 6; i++) {
  const l = document.createElement('label'), cap = document.createElement('span'), inp = document.createElement('input');
  inp.type = 'text'; inp.value = mine.sym[i] || ''; inp.placeholder = '—';
  inp.addEventListener('input', () => { mine.sym[i] = inp.value; showJson(); });
  l.appendChild(cap); l.appendChild(inp); $('syms').appendChild(l); symInputs.push({ cap });
}
function relabel() {
  const r = ((mine.rot % 6) + 6) % 6;
  symInputs.forEach((s, i) => { s.cap.textContent = PBAvatar.EDGE_NAMES[(i + r) % 6] + '边'; });
  $('rotV').textContent = `当前 ${r * 60}°`;
}
$('rotL').onclick = () => { mine.rot = (((mine.rot || 0) - 1) % 6 + 6) % 6; relabel(); showJson(); };
$('rotR').onclick = () => { mine.rot = ((mine.rot || 0) + 1) % 6; relabel(); showJson(); };
$('hue').value = mine.hue; $('hue').addEventListener('input', () => { mine.hue = +$('hue').value; showJson(); });
const ACC_NAME = { antenna: '天线', halo: '光环', crown: '冠', orbit: '轨道环', tail: '标签尾' };
PBAvatar.ACC_KINDS.forEach(k => {
  const l = document.createElement('label'), c = document.createElement('input'); c.type = 'checkbox';
  c.checked = (mine.acc || []).some(a => a.kind === k);
  c.onchange = () => { mine.acc = (mine.acc || []).filter(a => a.kind !== k); if (c.checked) mine.acc.push({ kind: k }); showJson(); };
  l.appendChild(c); l.appendChild(document.createTextNode(' ' + ACC_NAME[k])); $('accs').appendChild(l);
});
const adopt = (cfg) => { mine.bio = cfg.bio; mine.tech = cfg.tech; mine.seed = cfg.seed; showJson(); };
let rollN = 0;
$('reroll').onclick = () => { adopt(PBAvatar.makeConfig('我#' + (++rollN) + '-' + Math.random())); buildGallery(); };
if (!offline) $('save').textContent = '应用到本页';
$('save').onclick = () => {
  if (offline) localStorage.setItem(KEY, JSON.stringify(mine));
  $('saved').textContent = offline ? '已保存，大屏上的「我」已更新' : '形象仅在本页生效，刷新后重置';
};
function showJson() { $('json').textContent = JSON.stringify({ rot: mine.rot, sym: mine.sym, hue: mine.hue, acc: mine.acc }); $('saved').textContent = ''; }
relabel(); showJson();
const samples = [];
function buildGallery() {
  const grid = $('grid'); grid.replaceChildren(); samples.length = 0;
  for (let i = 0; i < 12; i++) {
    const cfg = PBAvatar.makeConfig('候选' + rollN + '#' + i);
    const c = div('card'), av = div('av'); c.appendChild(av);
    const s = document.createElement('small');
    s.textContent = '生物侧：' + cfg.bio.map(p => ({ flagella: '触须', arc: '弧刺', fork: '叉须', thorn: '钩刺' })[p.kind]).join('、') +
      '\n科技侧：' + cfg.tech.map(p => ({ shell: '外壳', bracket: '支架', diamond: '菱角', rod: '断续杆', fin: '棱刺' })[p.kind]).join('、');
    c.appendChild(s); c.onclick = () => adopt(cfg);
    grid.appendChild(c); samples.push({ av, cfg });
  }
}
buildGallery();

// ---------- 主循环 ----------
// 位置每帧更新（弹簧 + 阻尼，不出内框，撞框有受击效果）；形象重绘限 20 帧/秒，休息的 5 帧/秒
const K = 70, DAMP = 10, INSET = 8, R0 = 16;
// PB-52-5：形象按协作板比例缩放（跟模块一样大小不随屏幕固定）；缩到 DOT_AT 以下变成点：自己黄、别人白
const DOT_AT = 0.3, AV_MAX = 2.2;
const avScale = (m) => (m.state === 'rest' || m.script.length || m.dragging) ? 1 : Math.min(AV_MAX, vs);
let lastT = null, lastG = -1e9, prevView = [vx, vy, vs];
function gadgetKind(m) {
  if (m.state === 'wander') return PBAvatar.GADGETS[Math.floor(hashS(m.k + Math.floor(m.gT)) % 5)];
  return mode === 'manual' ? 'pen' : mode === 'git' ? 'hammer' : ['wrench', 'scope', 'wrench'][hashS(m.k + Math.floor(m.gT)) % 3];   // 改代码：扳手为主，偶尔示波器
}
function frame(ts) {
  requestAnimationFrame(frame);
  const t = ts / 1000, dt = lastT == null ? 0.016 : Math.min(0.05, t - lastT); lastT = t;
  if (!document.body.classList.contains('bm')) {
    if (ts - lastG < 50) return; lastG = ts;
    const tt = reduce ? 0 : t;
    $('pv').replaceChildren(PBAvatar.render(mine, { t: tt, active: $('pAct').checked, sleep: $('pSleep').checked, self: true }));
    samples.forEach(s => s.av.replaceChildren(PBAvatar.render(Object.assign({}, mine, { bio: s.cfg.bio, tech: s.cfg.tech }), { t: tt, active: true, self: true })));
    return;
  }
  if (document.body.classList.contains('ex')) return;   // 展开为编辑器时形象层被盖住，也不再计算（PB-37）
  // 视图变了：世界坐标里的锚点跟着协作板瞬移，形象凭惯性被甩出去
  if (prevView[0] !== vx || prevView[1] !== vy || prevView[2] !== vs) {
    const r = cvr();
    Object.values(M).forEach(m => {
      if (m.state === 'rest' || m.script.length || m.dragging) return;
      const wx = (m.ax - r.left - prevView[0]) / prevView[2], wy = (m.ay - r.top - prevView[1]) / prevView[2];
      m.ax = r.left + vx + wx * vs; m.ay = r.top + vy + wy * vs;
    });
    prevView = [vx, vy, vs];
  }
  const r = cvr(), minX = r.left + INSET + R0, maxX = r.right - INSET - R0, minY = r.top + INSET + R0, maxY = r.bottom - INSET - R0;
  let gadgets = Object.values(M).filter(m => t - m.gT < 2.6).length;
  Object.values(M).forEach(m => {
    if (docked && m.state === 'rest' && !m.dragging) {
      m.hidden = true; m.g.setAttribute('display','none'); m.out = false; return;
    }
    if (!m.dragging) {
      if (!runScript(m, t, dt)) { const [gx, gy, sp] = freeGoal(m, t); if (m.arrive || reduce) {
        m.ax = gx; m.ay = gy; m.vx = m.vy = 0;
        m.fastUntil = ts + 520; m.arrive = false;
      } else moveAnchor(m, gx, gy, dt, sp); }
      if (ts < m.fastUntil && !reduce && !m.script.length) {
        const u = Math.exp(-dt * 14);
        m.x = lerp(m.ax,m.x,u); m.y = lerp(m.ay,m.y,u);
      } else if (reduce || m.nobob) { m.x = m.ax; m.y = m.ay; m.vx = m.vy = 0; }
      else {
        m.vx += (K * (m.ax - m.x) - DAMP * m.vx) * dt; m.vy += (K * (m.ay - m.y) - DAMP * m.vy) * dt;
        m.x += m.vx * dt; m.y += m.vy * dt;
        if (!isFinite(m.x + m.y + m.ax + m.ay)) { m.x = m.ax = r.left + r.width / 2; m.y = m.ay = r.top + r.height / 2; m.vx = m.vy = 0; }   // 兜底：目标失效时回到中央
      }
      // PB-52-1：锚点在屏幕外（视角移走了）就不再挡在框上，照常移出去，由边上的箭头指示
      m.out = !m.script.length && m.state !== 'rest' && (m.ax < r.left || m.ax > r.right || m.ay < r.top || m.ay > r.bottom);
      // 内框：不出框；撞上时反弹一点并触发受击（飞去侧栏的脚本与休息区除外）
      if (!m.script.length && m.state !== 'rest' && !m.out) {
        let hit = 0;
        if (m.x < minX) { hit = Math.max(hit, -m.vx); m.x = minX; m.vx = Math.abs(m.vx) * 0.35; }
        if (m.x > maxX) { hit = Math.max(hit, m.vx); m.x = maxX; m.vx = -Math.abs(m.vx) * 0.35; }
        if (m.y < minY) { hit = Math.max(hit, -m.vy); m.y = minY; m.vy = Math.abs(m.vy) * 0.35; }
        if (m.y > maxY) { hit = Math.max(hit, m.vy); m.y = maxY; m.vy = -Math.abs(m.vy) * 0.35; }
        if (hit > 300 && t - m.hitT > 1) { m.hitT = t; m.hitKind = Math.random() < 0.5 ? 'blink' : 'shake'; }
      }
    }
    // 小工具：工作中 15～40 秒一次，游荡减半频率，同时最多 5 个（PB-45）
    if (!m.offline && m.state !== 'rest' && !m.dragging && t > m.gNext && gadgets < 5) {
      m.gT = t; m.gKind = gadgetKind(m); gadgets++;
      m.gNext = t + (m.state === 'wander' ? 2 : 1) * (15 + Math.random() * 25);
    }
    const bob = (m.nobob || m.state === 'rest' || reduce || m.dragging) ? 0 : Math.sin(t * 2 + m.ph) * 3;
    m.g.setAttribute('transform', `translate(${m.x.toFixed(1)} ${(m.y + bob).toFixed(1)})`);
    m.hidden = !!m.out && !m.dragging && (m.x < r.left || m.x > r.right || m.y < r.top || m.y > r.bottom);
    m.g.setAttribute('display', m.hidden ? 'none' : '');
    m.tag.textContent = m.tagText || '';
    if (m.carry && m.carry.el && !m.hidden) {
      const titled = altOn() && codeView === 'chord' && m.carry.range && areaShown(m.carry);   // PBE-43-3：标题已写编号，气泡会压住标题
      m.bub.setAttribute('display', titled ? 'none' : ''); m.bubT.textContent = m.carry.id;
      const rc = m.carry.el.getBoundingClientRect(), left = document.body.classList.contains('left');
      const sx = left ? rc.right : rc.left, sy = rc.top + rc.height / 2, k = Math.max(m.sc || 1, .6), ex = m.x + (titled ? 22 : 43) * k, ey = m.y + bob - (titled ? 0 : 29) * k;
      m.line.setAttribute('d', `M${sx} ${sy}C${(sx + ex) / 2} ${sy} ${(sx + ex) / 2} ${ey} ${ex} ${ey}`);
      m.line.setAttribute('display', rc.width ? '' : 'none');
    } else { m.bub.setAttribute('display', 'none'); m.line.setAttribute('display', 'none'); }
    const sleeping = (m.state === 'rest' && !m.script.length) || m.offline;   // 未上线：眼睛一直闭着（PB-40-3）
    const sc = avScale(m), dot = sc < DOT_AT;
    if (m.sc !== sc || m.dot !== dot) {   // 名字、标签、气泡跟着缩放挪位
      m.sc = sc; m.nameT.setAttribute('y', (20 * sc + 10).toFixed(1)); m.tag.setAttribute('y', (20 * sc + 22).toFixed(1));
      m.nameT.setAttribute('display', dot ? 'none' : ''); m.bub.setAttribute('transform', `scale(${Math.max(sc, .6).toFixed(3)})`);
      if (dot !== m.dot) { m.dot = dot; m.lastR = -1e9; }
    }
    if (dot) {
      if (m.lastR < 0) { m.lastR = ts; m.holder.replaceChildren(mk('circle', { r: m === M.me ? 4.5 : 3.5, fill: m === M.me ? '#f2c94c' : '#ffffff', opacity: m.offline ? .4 : .95 })); }
    } else if (ts - m.lastR >= (sleeping ? 200 : 50)) {
      m.lastR = ts;
      const hu = t - m.hitT, opts = { t: reduce ? 0 : t, active: m.state !== 'wander', sleep: sleeping, self: m === M.me };
      if (m.hitKind === 'blink' && hu < 0.25) opts.forceBlink = Math.sin(Math.PI * hu / 0.25);
      if (m.hitKind === 'shake' && hu < 0.4) opts.ampBoost = 2.6 * (1 - hu / 0.4);
      if (t - m.gT < 2.6) opts.gadget = { kind: m.gKind, u: (t - m.gT) / 2.6 };
      const sv = PBAvatar.render(m.cfg, opts);
      const z = 40 * sc; sv.setAttribute('width', z); sv.setAttribute('height', z); sv.setAttribute('x', -z / 2); sv.setAttribute('y', -z / 2);
      m.holder.replaceChildren(sv);
    }
  });
  drawArrows(r);
  // 牵引光束：我的眼睛 → 被拖的形象（PB-40-1）
  const beam = $('fxBeam');
  if (adrag && adrag.m !== M.me && M.me.tow) {
    const a = [M.me.x, M.me.y], b = [adrag.m.x, adrag.m.y], d = [];
    for (let i = -1; i <= 1; i++) { const mx = (a[0] + b[0]) / 2 + i * 5, my = (a[1] + b[1]) / 2 - 10 + i * 4; d.push(`M${a[0]} ${a[1]}Q${mx} ${my} ${b[0]} ${b[1]}`); }
    beam.setAttribute('d', d.join('')); beam.setAttribute('display', ''); beam.style.strokeDashoffset = String(-t * 60);
  } else beam.setAttribute('display', 'none');
}
// PB-52-1：屏外形象的边缘箭头。从协作板中心指向形象，落在内框上；自己黄色，其他白色；点击把视角移过去
function drawArrows(r) {
  const g = $('fxArr'), cx = r.left + r.width / 2, cy = r.top + r.height / 2, P = 22, used = [];
  const x0 = r.left + P, x1 = r.right - P, y0 = r.top + P, y1 = r.bottom - P;
  Object.values(M).forEach(m => {
    if (!m.hidden || (docked && m.state === 'rest')) { if (m.arr) m.arr.setAttribute('display', 'none'); return; }
    if (!m.arr) {
      m.arr = mk('g', { class: 'arr' }, g); mk('path', { d: 'M9 0L-6 -7L-3 0L-6 7Z' }, m.arr); mk('text', { 'text-anchor': 'middle', y: 18 }, m.arr);
      m.arr.addEventListener('click', () => {
        const rr = cvr(), wx = (m.ax - rr.left - vx) / vs, wy = (m.ay - rr.top - vy) / vs;
        vx = rr.width / 2 - wx * vs; vy = rr.height / 2 - wy * vs; applyView();
      });
    }
    const dx = m.x - cx, dy = m.y - cy, k = Math.min(Math.abs((dx > 0 ? x1 - cx : cx - x0) / (dx || 1e-6)), Math.abs((dy > 0 ? y1 - cy : cy - y0) / (dy || 1e-6)));
    let ax = cx + dx * k, ay = cy + dy * k;
    for (const u of used) if (Math.hypot(u[0] - ax, u[1] - ay) < 18) { if (ax <= x0 + 1 || ax >= x1 - 1) ay += 20; else ax += 20; }   // 同一处叠着就顺着边错开
    used.push([ax, ay]);
    const col = m === M.me ? '#f2c94c' : '#ffffff';
    m.arr.setAttribute('display', ''); m.arr.setAttribute('transform', `translate(${ax.toFixed(1)} ${ay.toFixed(1)})`);
    const [pth, txt] = m.arr.children;
    pth.setAttribute('transform', `rotate(${(Math.atan2(dy, dx) * 180 / Math.PI).toFixed(1)})`); pth.setAttribute('fill', col);
    txt.setAttribute('fill', col); txt.textContent = m === M.me ? '我' : m.name;
  });
}
requestAnimationFrame(frame);
