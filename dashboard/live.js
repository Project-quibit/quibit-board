// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// PB-68 实时大屏第一版：页面自带一份快照（pbb.1），之后每 2 秒向官网要一次。
// 服务器只给原始数据；模块分组、成员状态、动画全在这里推导（PB-33-4）。只读。
'use strict';
(function () {
  const init = document.getElementById('pb-live-init');
  if (!init) return;
  const boot = JSON.parse(init.textContent);
  const ME = boot.me || '';
  window.PB_MY_AVATAR = boot.avatar || null;   // PBE-39   // PBE-33：看板的人自己的账号（邮箱 @ 前部分）
  const snap0 = boot.snap, ORG = boot.org, TEAM = boot.team || '';
  const csrf = (document.querySelector('meta[name=csrf]') || {}).content || '';
  const REST_AFTER = 1800;   // 30 分钟没行动进休息区（PB-33-4 由页面计算）

  // ---------- 模块：按目录树在 40 块的预算里往下拆，再合并同类（PBE-24、PBE-26） ----------
  // ----2026-12-19 04:40 按目录大小拆出 186 块，太多；改成预算内拆分并合并同类目录 PBE-26s
  const DOC_RE = /^(docs?|设计手册|design|manual|手册)$/i, BUDGET = 40, MIN_MOD = 5, SPLIT_CODE = 15, SPLIT_DOC = 6;
  const clean = (p) => { p = String(p || '').replace(/^\/+/, ''); const w = p.search(/[*?\[]/); if (w >= 0) p = p.slice(0, p.lastIndexOf('/', w) + 1); return p; };
  const top = (p) => { p = clean(p); const i = p.indexOf('/'); return i > 0 ? p.slice(0, i) : ''; };
  const isDoc = (prefix) => prefix.split('/').some(seg => DOC_RE.test(seg));
  let scopes = [''], scopeStack = [];                 // 当前大屏看的范围（模块内大屏 = 这个模块的几个根目录）
  let owners = [];                                    // [根目录, 模块 id]，长的在前；文件归根目录最长的那个模块
  const inScope = (p) => scopes.some(r => p.startsWith(r));
  const rootOf = (p) => { p = clean(p); const o = owners.find(([r]) => p.startsWith(r)); return o ? o[0] : null; };
  const modOf = (p) => { p = clean(p); const o = owners.find(([r]) => p.startsWith(r)); return o ? o[1] : 'outside'; };
  const modId = (prefix) => prefix ? 'd-' + encodeURIComponent(prefix.replace(/\/$/, '')) : 'root';
  // 同类目录：去掉版本号、数字和常见后缀后名字相同（tnp-2.61.0.11 / tnp-2.62.0.3，game-source / gui-source 不算）
  const stem = (name) => name.toLowerCase().replace(/[-_. ]?v?\d+([._-]\d+)*[a-z]?$/, '').replace(/[-_.](source|src|lib|libs|old|new|bak|copy|test|tests)$/, '').replace(/s$/, '') || '#';   // 纯数字、纯版本号的目录名都算同类
  function tree(paths) {
    const mkNode = (prefix) => ({ prefix, files: 0, n: 0, kids: new Map() });
    const roots = new Map(scopes.map(r => [r, mkNode(r)]));
    paths.forEach(p => {
      const sc = scopes.filter(r => p.startsWith(r)).sort((a, b) => b.length - a.length)[0]; if (sc == null) return;
      let node = roots.get(sc); node.n++;
      const segs = p.slice(sc.length).split('/');
      segs.slice(0, -1).forEach(seg => { const k = node.prefix + seg + '/'; if (!node.kids.has(k)) node.kids.set(k, mkNode(k)); node = node.kids.get(k); node.n++; });
      node.files++;
    });
    return [...roots.values()];
  }
  const collapse = (node) => { while (!node.files && node.kids.size === 1) node = [...node.kids.values()][0]; return node; };   // 单子目录直接穿过
  // 两块并成「其他」
  const mergeUnits = (a, b) => ({ nodes: [...a.nodes, ...b.nodes], n: a.n + b.n, parent: a.parent, other: (a.other || 1) + (b.other || 1) });
  // 块数超过 room：留下最大的 room-1 块，其余并成一块「其他」
  const squeeze = (units, room) => { if (units.length <= room) return units; units = [...units].sort((a, b) => b.n - a.n);
    const keep = units.slice(0, Math.max(1, room - 1)); return [...keep, units.slice(keep.length).reduce(mergeUnits)]; };
  // 拆开一个目录：够大的子目录各成一块，同类的合成一块，太小的留在本层；块数超过 room 时把最小的几块并成「其他」
  function children(node, room, minMod) {
    const big = [], small = [];
    [...node.kids.values()].map(collapse).forEach(k => (k.n < minMod ? small : big).push(k));
    const leftover = node.files + small.reduce((a, k) => a + k.n, 0);
    const byStem = new Map();
    big.forEach(k => { const key = stem(k.prefix.slice(node.prefix.length, -1)); if (!byStem.has(key)) byStem.set(key, []); byStem.get(key).push(k); });
    let units = [...byStem.values()].map(nodes => ({ nodes, n: nodes.reduce((a, k) => a + k.n, 0), parent: node.prefix }));
    const fit = leftover ? room - 1 : room;
    if (units.length > 2 * fit && fit < 8) return [];   // 一半以上要并进「其他」：拆了反而看不清，整块保留
    units = squeeze(units, fit);
    if (leftover) units.push({ nodes: [node], n: leftover, self: true, parent: node.prefix });
    return units;
  }
  function partition(paths) {
    let units = [];
    let total = 1;
    tree(paths).forEach(r => { r = collapse(r); units.push(...(r.kids.size ? children(r, BUDGET, 1) : [{ nodes: [r], n: r.n, self: true, parent: r.prefix }])); });   // 第一级总是拆开
    if (units.length === 1 && units[0].nodes.length > 1)   // 整屏只剩一块同类：拆回各个目录
      units = squeeze(units[0].nodes.map(k => ({ nodes: [k], n: k.n, parent: units[0].parent })), BUDGET);
    units = squeeze(units, BUDGET);
    const weight = (u) => u.n * (isDoc(u.nodes[0].prefix) ? 20 : 1);   // 手册优先拆开，一章一块
    total = units.reduce((a, u) => a + weight(u), 0) || 1;
    for (;;) {                                        // 贪心：每次拆最大的那块，按它占全项目的比例分给它块数，直到用满 40 块
      const free = BUDGET - units.length;
      if (free < 1) break;
      const cand = units.filter(u => u.nodes.length === 1 && !u.self && u.nodes[0].kids.size && u.n > (isDoc(u.nodes[0].prefix) ? SPLIT_DOC : SPLIT_CODE))
        .sort((a, b) => weight(b) - weight(a));
      let done = false;
      for (const u of cand) {
        const room = Math.min(free + 1, Math.max(2, Math.round(BUDGET * weight(u) / total)));
        const ch = children(u.nodes[0], room, MIN_MOD);
        if (ch.length < 2) { u.self = u.self || false; u.fixed = true; continue; }
        units.splice(units.indexOf(u), 1, ...ch); done = true; break;
      }
      if (!done) break;
    }
    // 收尾：零散几个文件的块并进同一层最小的块（第一级不并）
    const tiny = (u) => !u.keep && u.n < MIN_MOD && (paths.length >= 200 || !scopes.includes(u.parent));   // 小项目的第一级不并
    for (let k = units.findIndex(tiny); k >= 0; k = units.findIndex(tiny)) {
      const a = units[k], sib = units.filter(u => u !== a && u.parent === a.parent).sort((x, y) => x.n - y.n)[0];
      if (!sib) { if (scopes.includes(a.parent)) { a.keep = true; continue; } a.parent = scopes.find(r => a.parent.startsWith(r)) ?? ''; continue; }
      units = units.filter(u => u !== a && u !== sib); units.push(mergeUnits(a, sib));
    }
    return units;
  }
  const relName = (prefix) => { const sc = scopes.filter(r => prefix.startsWith(r)).sort((a, b) => b.length - a.length)[0] || ''; return prefix.slice(sc.length).replace(/\/$/, ''); };
  const common = (ps) => ps.reduce((a, b) => { let i = 0; while (i < a.length && a[i] === b[i]) i++; return a.slice(0, a.lastIndexOf('/', i - 1) + 1); });
  function unitInfo(u) {
    const prefixes = u.nodes.map(k => k.prefix), first = relName(prefixes[0]);
    const short = (x) => { const parts = x.split('/'); return parts.length > 2 ? '…/' + parts.slice(-2).join('/') : x; };
    let name = u.self ? (first ? short(first) + '（本层）' : (scopes[0] ? short(relName(scopes[0])) || '本层' : '根目录')) : short(first);
    if (u.other) name = (relName(u.parent) ? short(relName(u.parent)) + ' · ' : '') + `其他 ${u.other} 块`;
    else if (prefixes.length > 1) name = `${short(first)} 等 ${prefixes.length} 个同类`;
    return { id: modId(prefixes[0]) + (prefixes.length > 1 ? '+' + prefixes.length : '') + (u.self ? '~' : ''), name, prefixes, root: prefixes.length > 1 ? common(prefixes) : prefixes[0], kind: isDoc(prefixes[0]) ? 'doc' : 'code' };
  }
  // ----2026-12-19 04:40 按目录大小拆出 186 块，太多；改成预算内拆分并合并同类目录 PBE-26e
  function collectPaths(s) {
    const out = new Set(s.paths || []);
    Object.keys(s.smoke||{}).forEach(k=>out.add(k==='.'?'./':k+'/'));
    (s.members || []).forEach(m => [...(m.files || []), ...(m.leases || []), ...(m.area || [])].forEach(p => out.add(p)));
    (s.tasks || []).forEach(t => (t.range || []).forEach(p => out.add(p)));
    return [...out].filter(p => typeof p === 'string' && p && (!/[*?\[]/.test(p) || top(p)));
  }
  const groups = new Map();
  // ----2026-12-19 00:01 重新生成快照中的模块和冒烟状态 BH-80s
  function regroup(s){
    groups.clear();
  const paths = collectPaths(s).filter(p => inScope(clean(p)));
  const units = partition(paths.map(clean).filter(p => p && !p.endsWith('/') && !/[*?\[]/.test(p)));
  owners = [];
  units.forEach(u => { const info = unitInfo(u);
    groups.set(info.id, { ...info, files: [], work: [], smoke: { state: 'none', runs: [] } });
    info.prefixes.forEach(r => owners.push([r, info.id])); });
  owners.sort((a, b) => b[0].length - a[0].length);
  paths.forEach(p => {
    const g = groups.get(modOf(p)); if (!g) return;
    const rel = clean(p).slice(g.root.length);
    if (rel && !/[*?\[]/.test(p) && !rel.endsWith('/') && !g.files.includes(rel)) g.files.push(rel);
  });
  if (!groups.size) { groups.set('root', { id: 'root', name: '根目录（还没有改动）', kind: 'code', root: '', prefixes: [''], files: [], work: [], smoke: { state: 'none', runs: [] } }); owners = [['', 'root']]; }
  people(s).forEach(m => (m.files || []).forEach(f => { const g = groups.get(modOf(f)); if (g) g.work.push([m.mine ? 'me' : m.key, g.root ? f.slice(g.root.length) : f, m.intent || '']); }));
  window.PB_FILE_REFS = (s.refs || []).slice(0, 20000).map(([i, j]) => [s.paths[i], s.paths[j]]).filter(([a, b]) => a && b);   // PB-43-5
  window.PB_LAYOUT = s.layout || {};
  window.PB_MODULES = { mods: [...groups.values()], edges: edgesOf(s), docs: docsOf(s), probe: probeOf(s) };
    for(const [module,runs] of Object.entries(s.smoke||{})){
      const g=groups.get(module==='.'?modOf('x'):modOf(module+'/x'));
      if(!g||!runs.length)continue;
      g.smoke={state:({run:'testing',pass:'built',fail:'failed'})[runs[0].result]||'none',
        runs:runs.map(x=>({...x,who:module,when:new Date(x.time*1000).toLocaleString(),cmd:''}))};
    }
  }
  // ----2026-12-19 02:20 实时大屏没有连线、手册只到文件 PBE-29s
  // PBE-29：文件之间的引用（快照 refs，PBS-32）汇总成模块之间的连线，一屏最多 60 条
  function edgesOf(s) {
    const P = s.paths || [], cnt = new Map(), dir = new Map();
    (s.refs || []).forEach(([i, j]) => {
      const pa = P[i], pb = P[j]; if (pa == null || pb == null || !inScope(pa) || !inScope(pb)) return;
      const a = modOf(pa), b = modOf(pb); if (a === b || !groups.has(a) || !groups.has(b)) return;
      const k = a < b ? a + '\n' + b : b + '\n' + a; cnt.set(k, (cnt.get(k) || 0) + 1);
      const d = a + '\n' + b; dir.set(d, (dir.get(d) || 0) + 1);                  // PBE-41：a 文件引用 b 文件
    });
    const keep = [...cnt].sort((x, y) => y[1] - x[1]);           // PBE-29（2026-12-19 03:20 改）：有引用就连，不限条数
    return keep.map(([k, n]) => { const [a, b] = k.split('\n');
      const doc = groups.get(a).kind === 'doc' || groups.get(b).kind === 'doc';
      const ab = dir.get(a + '\n' + b) || 0, ba = dir.get(b + '\n' + a) || 0;
      return { a, b, n, ab, ba, src: ab >= ba ? a : b, label: `${n} 处引用`, kind: doc ? 'doc' : 'code' }; });
  }
  // PBE-44：运行时探测（PBS-35）汇总到模块：次数、两个方向、活跃度（已衰减到快照时间）、最后一次
  function probeOf(s) {
    const P = s.paths || [], acc = new Map();
    (s.probe || []).forEach(([i, j, n, rec, last]) => {
      const pa = P[i], pb = P[j]; if (pa == null || pb == null || !inScope(pa) || !inScope(pb)) return;
      const a = modOf(pa), b = modOf(pb); if (a === b || !groups.has(a) || !groups.has(b)) return;
      const k = a < b ? a + '\n' + b : b + '\n' + a, e = acc.get(k) || { n: 0, ab: 0, ba: 0, act: 0, last: 0 };
      const [x] = k.split('\n'); e.n += n; if (a === x) e.ab += n; else e.ba += n; e.act += rec; e.last = Math.max(e.last, last); acc.set(k, e);
    });
    const ago = (t) => { const m = Math.max(0, Math.round(((s.t || Date.now() / 1000) - t) / 60)); return m < 1 ? '刚刚' : m < 60 ? m + ' 分钟前' : Math.round(m / 60) + ' 小时前'; };
    return [...acc].map(([k, e]) => { const [a, b] = k.split('\n');
      return { a, b, ...e, src: e.ab >= e.ba ? a : b, label: `${e.n} 次调用 · ${ago(e.last)}`, kind: 'code', runtime: true }; });
  }
  // PBE-30：一份手册文件一列，列里是条目；没有标题的手册文件并成「其他文档」
  function docsOf(s) {
    const heads = s.heads || {}, cols = [];
    Object.entries(heads).filter(([p]) => inScope(p) && (isDoc(p) || /(^|\/)(readme|goal|bug hotspot|handoff)[^/]*\.md$/i.test(p)))
      .sort((x, y) => y[1].length - x[1].length).slice(0, 40)
      .forEach(([p, hs]) => cols.push({ id: 'doc-' + encodeURIComponent(p), name: p.split('/').slice(-2).join('/').replace(/\.md$/i, ''), path: p,
        items: hs.map(([eid, title, level]) => ({ eid, title, body: p, level: level || 2 })) }));
    const rest = (s.paths || []).filter(p => inScope(p) && isDoc(p) && !heads[p]);
    if (rest.length && cols.length < 41) cols.push({ id: 'doc-other', name: '其他文档', path: '', items: rest.slice(0, 200).map((p, i) => ({ eid: String(i + 1), title: p.split('/').pop(), body: p, whole: true })) });
    // 手册之间：条目编号前缀属于哪一列（这一列多数条目用这个前缀），xref 引用到它就连线
    const owner = {};
    cols.forEach(c => { const n = {}; c.items.forEach(e => { const m = /^([A-Z][A-Z0-9]*)-/.exec(e.eid); if (m) n[m[1]] = (n[m[1]] || 0) + 1; });
      const best = Object.entries(n).sort((x, y) => y[1] - x[1])[0]; if (best && best[1] >= 2 && !owner[best[0]]) owner[best[0]] = c.id; });
    const cnt = new Map();
    cols.forEach(c => ((s.xref || {})[c.path] || []).forEach(pre => { const o = owner[pre]; if (!o || o === c.id) return;
      const k = [c.id, o].sort().join('\n'); cnt.set(k, (cnt.get(k) || 0) + 1); }));
    const edges = [...cnt].map(([k]) => { const [a, b] = k.split('\n'); return { a, b, label: '条目引用', kind: 'doc' }; });
    return { cols, edges };
  }
  // ----2026-12-19 02:20 实时大屏没有连线、手册只到文件 PBE-29e
  regroup(snap0);
  const machines=t=>(t.members||[]).map(x=>typeof x==='string'?x:x.machine).filter(Boolean);
  // ----2026-12-19 00:01 重新生成快照中的模块和冒烟状态 BH-80e
  window.PB_MANUALS = {};
  // ----2026-12-19 02:50 实时大屏条目「在侧栏打开」没反应（快照没有正文） PBE-38s
  const docCache = {};
  function section(text, e) {
    if (e.whole) return text;
    const lines = text.split(/\r?\n/), esc = e.eid.replace(/[-.]/g, '\\$&'), hd = new RegExp('^(#{2,4})\\s+' + esc + '(?=[\\s:：、.（(]|$)');
    let fence = false, start = -1, lv = 0;
    for (let i = 0; i < lines.length; i++) {
      if (/^\s*(```|~~~)/.test(lines[i])) { fence = !fence; continue; }
      if (fence) continue;
      const h = /^(#{1,6})\s/.exec(lines[i]);
      if (start < 0) { const m = hd.exec(lines[i]); if (m) { start = i; lv = m[1].length; } }
      else if (h && h[1].length <= lv) return lines.slice(start, i).join('\n');
    }
    return start < 0 ? null : lines.slice(start).join('\n');
  }
  window.PBOpenDocEntry = async (e) => {
    const path = e.body, name = path.split('/').slice(-2).join('/');
    window.openDocText(name, e.whole ? path : `${e.eid} ${e.title}`, '正在读取…');
    try {
      if (docCache[path] == null) {
        const r = await fetch('/', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify({ op: 'board.doc', org: ORG, path }) });
        if (!r.ok) return window.openDocText(name, e.title, r.status === 404 ? '服务器上还没有这份文件的内容（还没同步，或已删除）。' : '暂时读不到，稍后再试。', true);
        docCache[path] = (await r.json()).text || '';
      }
      const body = section(docCache[path], e);
      window.openDocText(name, e.whole ? path : `${e.eid} ${e.title}`, body == null ? '文件里找不到这一条（可能刚改过编号）。' : body, body == null);
    } catch (err) { window.openDocText(name, e.title, '暂时读不到，稍后再试。', true); }
  };
  // ----2026-12-19 02:50 实时大屏条目「在侧栏打开」没反应 PBE-38e

  // ---------- git 树：往期历史 + 挂接的提交（PBE-31） ----------
  // ----2026-12-19 02:20 git 树只有接入后的提交，而且按时间连成一条线 PBE-31s
  function repoOf(s) {
    const cs = [...new Map((s.commits || []).map(c => [(c.repo || '') + ':' + c.id, c])).values()].sort((a, b) => a.t - b.t);
    const key = (c, h) => h + (c.repo ? '@' + c.repo : ''), have = new Set(cs.map(c => key(c, c.id)));
    const anyParents = cs.some(c => (c.parents || []).length);
    const commits = cs.map((c, i) => {
      const ps = (c.parents || []).filter(p => have.has(key(c, p)));
      let parent = ps.length ? key(c, ps[0]) : null;
      if (!anyParents && i) parent = key(cs[i - 1], cs[i - 1].id);            // 旧数据没有父提交：按时间连
      return { h: key(c, c.id), parent, merge: ps[1] ? key(c, ps[1]) : null,
        msg: (c.subject || `${c.files} 个文件`) + ` · +${c.add} −${c.del}`,
        author: c.author || keyOfMachine(s, c.machine), when: new Date(c.t * 1000).toLocaleString(), files: {} };
    });
    if (!commits.length) return { branches: { main: '0000000' }, commits: [{ h: '0000000', parent: null, msg: '还没有挂接的提交', author: '', when: '', files: {} }] };
    const repos = [...new Set(cs.map(c => c.repo || ''))].sort((a, b) => cs.filter(c => (c.repo || '') === b).length - cs.filter(c => (c.repo || '') === a).length);
    const branches = {};
    const kid = {}; cs.forEach(c => (c.parents || []).forEach(p => { kid[key(c, p)] = c; }));   // PBE-59：同一父提交留时间最晚的子提交
    repos.forEach((r, i) => { let last = [...cs].reverse().find(c => (c.repo || '') === r);
      for (let n = 0; n < cs.length && kid[key(last, last.id)]; n++) last = kid[key(last, last.id)]; branches[i ? r || 'other' : 'main'] = key(last, last.id); });
    return { branches, commits };
  }
  // ----2026-12-19 02:20 git 树只有接入后的提交，而且按时间连成一条线 PBE-31e
  window.PB_REPO = repoOf(snap0);
  window.PB_LIVE = { org: ORG, team: TEAM };
  window.PBSetLayout = async (key, value) => {                      // PB-43-5、PBS-46-1
    try {
      const r = await fetch('/', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify({ op: 'board.layout', org: ORG, key, value }) });
      return r.ok && (await r.json()).ok === true;
    } catch (e) { return false; }
  };

  // PBE-55、PBE-56：本人去休息、新建任务
  const act = async (op, body) => {
    try {
      const r = await fetch('/', { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify({ op, org: ORG, ...body }) });
      return r.ok ? await r.json() : { ok: false, error: { 401: 'login', 403: 'login', 404: 'not_member', 413: 'too_long', 429: 'rate' }[r.status] || 'off' };
    } catch (e) { return { ok: false, error: 'off' }; }
  };
  let restHold = null;                                                // 刚拖完，快照还没跟上时先按本人的操作显示
  window.PBSetRest = async (on) => {
    const h = restHold = { on, until: Date.now() + 15000 }, r = await act('board.rest', { on });
    if (!r.ok && restHold === h) restHold = null;
    return r;
  };
  window.PBPublishTask = (t) => act('board.task', t);
  // 模块 id → 路径范围：整个模块「目录/**」，本层「目录/*」，子模块按子目录；不是目录的子模块退回所在模块
  window.PBGlobsOf = (ids) => [...new Set(ids.flatMap(id => {
    const g = groups.get(id); if (g) return g.prefixes.map(p => p + (id.endsWith('~') ? '*' : '**'));
    const q = H.subPath(id); if (!q) return [];
    return q.dir ? [q.dir + '**'] : (groups.get(q.mod)?.prefixes || []).map(p => p + '**');
  }))];

  // ---------- 成员 ----------
  const cfgOf = (m) => m.appearance && m.appearance.avatar && Array.isArray(m.appearance.avatar.sym) ?
    Object.assign(PBAvatar.makeConfig(m.appearance.avatar.seed || m.id), m.appearance.avatar) :   // PBE-39：账号保存的完整形象
    m.appearance && m.appearance.hue != null ?
    PBAvatar.makeConfig('profile-' + m.appearance.style,{hue:m.appearance.hue}) : PBAvatar.makeConfig((m.account || '') + '/' + m.name, { acc: [] });   // PBE-39：默认不带文字符号
  const now = () => Date.now() / 1000;
  function want(m, s) {
    const idle = !m.last_action || now() - m.last_action > REST_AFTER;
    if (!m.online || (s.rest || []).includes(m.account)) return { state: 'rest' };   // PBE-55
    const own = (s.tasks || []).filter(t => t.state !== 'verified' && t.state !== 'verifying' && machines(t).some(x => (m.ids || [m.id]).includes(x)));
    const tk = own[0];                                                // PBE-52-3：在验证的不画区域，形象也不进去
    if (tk) return { state: 'box', task: tk.id, mod: modOf((tk.range || [])[0] || (m.files || [])[0]) };
    if (idle) return {state:'rest'};
    if ((m.files || []).length) return { state: 'orbit', mod: modOf(m.files[0]) };
    return { state: 'wander' };
  }
  // ----2026-12-19 02:45 同一账号多台设备在大屏上出现多个形象 PBE-33s
  function people(s) {
    const by = new Map();
    (s.members || []).forEach(m => { const k = m.account || m.id; if (!by.has(k)) by.set(k, []); by.get(k).push(m); });
    return [...by].map(([acct, ds]) => {
      ds.sort((a, b) => (b.online - a.online) || ((b.last_action || 0) - (a.last_action || 0)));
      const rep = ds[0], uni = (f) => [...new Set(ds.flatMap(d => d[f] || []))];
      const latest = [...ds].sort((a, b) => (b.seq || 0) - (a.seq || 0))[0];
      return { ...rep, key: 'x' + (rep.account ? 'u-' + rep.account : rep.id), ids: ds.map(d => d.id), online: ds.some(d => d.online),
        last_action: Math.max(...ds.map(d => d.last_action || 0)) || null, files: uni('files'), leases: uni('leases'), area: uni('area'),
        intent: latest.intent || rep.intent, seq: Math.max(...ds.map(d => d.seq || 0)), mine: !!ME && rep.account === ME };
    });
  }
  const keyOfMachine = (s, mid) => { if (String(mid).startsWith('web:')) return mid.slice(4) === ME ? 'me' : 'xu-' + mid.slice(4);   // PBS-57-2
    const p = people(s).find(x => x.ids.includes(mid)); return p ? p.key : 'x' + mid; };
  // ----2026-12-19 02:45 同一账号多台设备在大屏上出现多个形象 PBE-33e
  window.PBLiveInit = (M, addMember) => {
    people(snap0).filter(m => !m.mine).forEach(m => {
      const w = want(m, snap0), k = m.key;
      addMember(k, m.name, cfgOf(m), w.state === 'box' ? 'orbit' : w.state, { mod: groups.has(w.mod) ? w.mod : null, live: m });   // 任务在载入后由 apply 补上
    });
  };

  let H = null, lastSeq = {}, seenCommits = new Set((snap0.commits || []).map(c => c.id)), seenConf = new Set();
  function applyTasks(s) {
    const T = H.TASKS, ids = new Set();
    (s.tasks || []).forEach(t => {
      ids.add(t.id);
      let x = T.find(y => y.id === t.id);
      if (!x) { x = { id: t.id }; T.push(x); }
      const range = (H.subRangeOf && H.subRangeOf(t.range)) || [...new Set((t.range || []).map(modOf).filter(id => groups.has(id)))];   // PB-43-5
      Object.assign(x, { batch: t.batch || '', title: t.title, desc: t.desc || '', poster: keyOfMachine(s, t.poster), posterName: t.poster_name, claimerName: (t.members || [])[0]?.name, claimer: machines(t)[0] ? keyOfMachine(s, machines(t)[0]) : null,
        state: { verifying: 'verifying', verified: 'verified' }[t.state] || ((t.members || []).length ? 'claimed' : 'pending'), note: t.note || '', files: t.files || [], range: range.length ? range : null, src: range.length ? 'manual' : 'none' });
    });
    for (let i = T.length - 1; i >= 0; i--) if (!ids.has(T[i].id)) { if (T[i].el) T[i].el.remove(); T.splice(i, 1); }
  }
  function applyMembers(s) {
    const M = H.M, ids = new Set(), inRest = (s.rest || []).includes(ME);
    if (restHold && (restHold.on === inRest || Date.now() > restHold.until)) restHold = null;
    H.meRest(restHold ? restHold.on : inRest);                          // PBE-55
    people(s).forEach(m => {
      if (m.mine) { const me = M.me; if (me) { me.live = m; if (me.state !== 'rest') me.tagText = m.intent ? m.intent.slice(0, 16) : ''; } return; }   // 自己账号的设备显示在「我」身上
      const k = m.key; ids.add(k);
      if (!M[k]) { H.addMember(k, m.name, cfgOf(m), 'wander', { live: m }); H.initAvatar(M[k]); M[k].arrive = true; }
      const a = M[k], w = want(m, s);
      if(a.name!==m.name || JSON.stringify(a.live?.appearance)!==JSON.stringify(m.appearance)){
        a.cfg=cfgOf(m);a.name=m.name;a.nameT.textContent=m.name;
      }
      a.live = m; a.tagText = m.online && (s.rest || []).includes(m.account) ? '去休息了' : m.intent ? m.intent.slice(0, 16) : '';
      if (w.state === 'rest') {
        if (a.state !== 'rest') { if (a.task) H.leaveTask(a); a.task = null; a.carry = null; H.ensureSlot(a); a.state = 'rest'; a.offline = true; a.arrive = true; }
      } else {
        if (a.state === 'rest') { H.dropSlot(a); a.offline = false; a.arrive = true; }
        const mod = groups.has(w.mod) ? w.mod : null;
        if (a.state !== w.state || a.mod !== mod || a.task !== (w.task || null)) {
          a.state = w.state; a.mod = mod; a.task = w.task || null; a.carry = w.task ? H.TASKS.find(t => t.id === w.task) || null : null; a.wt = null; a.ww = null; a.arrive = true;
        }
      }
      if (lastSeq[k] != null && m.seq > lastSeq[k] && m.intent) H.toast(`${m.name}：${m.intent.slice(0, 40)}`, 'in');
      lastSeq[k] = m.seq;
    });
    Object.keys(M).forEach(k => { if (k.startsWith('x') && !ids.has(k)) { const a = M[k]; if (a.g) a.g.remove(); if (a.line) a.line.remove(); H.dropSlot(a); delete M[k]; } });
  }
  function applyCommits(s) {
    (s.commits || []).slice().reverse().forEach(c => {
      if (seenCommits.has(c.id)) return; seenCommits.add(c.id);
      const a = H.M[keyOfMachine(s, c.machine)];
      if (a && window.pbFloatStat) window.pbFloatStat({ add: c.add, del: c.del }, a.g);   // PB-62
    });
  }
  function applyConflicts(s) {
    (s.conflicts || []).forEach(c => {
      const key = c.path + '|' + c.early + '|' + c.assignee;
      if (seenConf.has(key)) return; seenConf.add(key);
      const a = H.M[keyOfMachine(s, c.early)], b = H.M[keyOfMachine(s, c.assignee)];
      H.toast(`冲突：${c.path}（${a ? a.name : '?'} 与 ${b ? b.name : '?'} 改到同一行，正在协商）`);
    });
  }
  async function pairRequest(op,payload) {
    const r=await fetch('/',{method:'POST',credentials:'same-origin',cache:'no-store',
      headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
      body:JSON.stringify({op:'board.pair.'+op,region:snap0.region,payload})});
    if(!r.ok)throw Error(String(r.status));
    return r.json();
  }
  async function finishPair() {
    // ----2026-12-19 00:20 正则多转义一层，#pair= 永远匹配不上 PBE-21s
    const match=/^#pair=([0-9a-f]{32}\.[0-9a-f]{64}\.[0-9a-f]{128})$/.exec(location.hash);
    // ----2026-12-19 00:20 正则多转义一层，#pair= 永远匹配不上 PBE-21e
    if(!match)return;
    history.replaceState(null,'',location.pathname);
    const request=match[1], [id,pub]=request.split('.');
    const manual=id==='0'.repeat(32);
    if(manual && !confirm('仅在你本人刚发起接入、且客户端公钥前缀为 '+pub.slice(0,12)+' 时确认。允许该设备读写团队「'+TEAM+'」的 '+snap0.region+' 吗？'))return;
    try{
      const r=await pairRequest(manual?'confirm':'finish',request);
      H.toast('设备已接入 '+r.machine);
      dismissed=true;
      if(hint)hint.remove();
    }catch(e){H.toast('配对未完成，请在本浏览器重新复制接入指令');}
  }
  // ---------- 空团队提示（WEB-46-5） ----------
  let hint = null, dismissed = false;
  function emptyHint(s) {
    const empty = !(s.members || []).length && !(s.tasks || []).length && !(s.commits || []).length;
    const KEY = 'pb-live-seen-' + ORG;   // WEB-46-6：第一次进入这个团队也提示
    let first = false; try { first = !localStorage.getItem(KEY); } catch (e) {}
    if (!empty && !first) { if (hint) { hint.remove(); hint = null; } return; }
    if (hint || dismissed) return;
    const region = s.region || '';
    const ask = id => '请从 https://github.com/Project-quibit/quibit-board/releases/latest 下载 pb 客户端并核对发布哈希，先阅读 skill 目录下 project-manual、git-collab、quibit-board 三份 SKILL.md。用当前项目的 Git 工作树执行 python -m pb init --server wss://quibit.work/pbg --region '+region+' --pair '+id+'；步同步属于高级功能，先向我说明会上传什么，我同意后执行 python -m pb feature request sync，由我在浏览器里点同意，然后执行 python -m pb status 核对在线状态。复用本机已登录的浏览器，不要索要邮箱或登录凭据。';
    hint = document.createElement('div');
    hint.style.cssText = 'position:fixed;left:50%;top:42%;transform:translate(-50%,-50%);max-width:min(560px,86vw);z-index:50;' +
      'background:rgba(10,14,20,.92);border:1px solid rgba(120,200,255,.35);border-radius:12px;padding:16px 18px;color:#dfe8f0;font-size:14px;line-height:1.7';
    const p = document.createElement('div');
    p.textContent = (empty ? '团队里还什么都没有。' : '第一次来这个团队？') + '让你的 AI agent 下载 pb 客户端（CLI / MCP），阅读其中的 skill，替你登录、登记本机并接入。';
    const c = document.createElement('div');
    c.style.cssText = 'margin-top:10px;padding:8px 10px;border-radius:8px;background:rgba(255,255,255,.06);font-size:12px;color:#b9c7d3;user-select:all;word-break:break-all';
    c.textContent = '点击下方按钮授权同机浏览器配对，10 分钟内将指令粘贴给可信 agent。设备可读写本区域，自动同步工作区。';
    const b = document.createElement('button'); b.type = 'button'; b.textContent = '复制给 agent';
    b.style.cssText = 'margin-top:10px;padding:6px 12px;border-radius:8px;border:1px solid rgba(120,200,255,.5);background:transparent;color:#9fd6ff;font-size:13px;cursor:pointer';
    b.addEventListener('click',async()=>{
      b.disabled=true;
      try {
        const {request}=await pairRequest('prepare');
        const text=ask(request);
        try{await navigator.clipboard.writeText(text);b.textContent='已复制 · 10 分钟有效';}
        catch(e){c.textContent=text;b.textContent='请手动选中复制';}
      }catch(e){b.textContent='请重新登录后再试';}
      finally{b.disabled=false;}
    });
    const x = document.createElement('button'); x.type = 'button'; x.textContent = '知道了';
    x.style.cssText = b.style.cssText + ';margin-left:8px;border-color:rgba(255,255,255,.25);color:#b9c7d3';
    x.addEventListener('click', () => { try { localStorage.setItem(KEY, '1'); } catch (e) {} hint.remove(); hint = null; dismissed = true; });
    hint.append(p, c, b, x); document.body.appendChild(hint);
  }
  let graphKey='',gitKey='';
  function apply(s) {
    // ----2026-12-19 00:01 仅在内容变更时重绘对应图层 BH-80s
    const next=JSON.stringify([s.layout,scopes,s.paths,(s.refs||[]).length,(s.probe||[]).slice(0,80).map(r=>[r[2],Math.round(r[3])]),Object.keys(s.heads||{}).length,s.smoke,s.tasks,s.members.map(m=>[m.id,m.files,m.leases,m.area,m.intent])]);
    const git=JSON.stringify([s.commits,s.tasks,s.members.map(m=>[m.id,m.online,want(m,s).state])]);
    const graphChanged=graphKey!==next,gitChanged=gitKey!==git;
    if(graphChanged){regroup(s);H.updateLiveModules(window.PB_MODULES.mods, window.PB_MODULES.edges, window.PB_MODULES.docs, window.PB_MODULES.probe);}
    if(gitChanged)window.PB_REPO=repoOf(s);
    // ----2026-12-19 00:01 仅在内容变更时重绘对应图层 BH-80e
    let badge = document.getElementById('poolNotice');
    if (!badge) {
      badge=document.createElement('aside'); badge.id='poolNotice';   // 位置在 index.html，给聊天小栏让位（PBE-49-10）
      document.body.appendChild(badge);
    }
    const notices=[];
    if(s.self_host&&s.self_host.effective) notices.push('你的组织启用了自主持协作策略，大屏为历史内容仅供参考');   // PB-99-7
    if(s.pool_until>now()) notices.push('流量池已满，下次补充时间 '+new Date(s.pool_until*1000).toLocaleString());
    if(s.gift && now()-s.gift[2]<60) notices.push(s.gift[0]+' 往团队资金池贡献 '+s.gift[1]+' 积分');
    badge.textContent=notices.join(' · '); badge.hidden=!notices.length;
    emptyHint(s);
    if (window.PBChat) window.PBChat.update(s.chat, chatLock(s));
    applyTasks(s); applyMembers(s); applyCommits(s); applyConflicts(s);
    if(H.mode==='git'?gitChanged:graphChanged){
      H.drawBoard();
      if(!graphKey)H.fitView();
    }
    graphKey=next;gitKey=git;
    H.renderTasks(); H.renderRanges();
    const n = (s.members || []).filter(m => m.online).length;
    const st = document.getElementById('liveState'); if (st) st.textContent = `${n} 台在线 · ${new Date(s.t * 1000).toLocaleTimeString()} 更新`;
  }
  // ----2026-12-19 04:40 双击模块打开模块内大屏 PBE-27s
  let lastSnap = snap0, lastVer = boot.ver || '';   // WEB-60：带上版本号，服务器只回变化
  function setScope(next, push) {
    if (push) scopeStack.push(scopes); scopes = next;
    graphKey = ''; apply(lastSnap); crumb();
  }
  // ----2026-12-19 02:50 模块内导航放进顶部导航栏，不单独浮一块 PBE-27s
  function crumb() {
    let bar = document.getElementById('scopeBar');
    if (!bar) { bar = document.createElement('span'); bar.id = 'scopeBar';
      bar.style.cssText = 'display:none;gap:6px;align-items:center;margin-left:10px;color:#c9ecff;font-size:13px;white-space:nowrap';
      const host = document.getElementById('btnMode')?.parentElement || document.querySelector('header') || document.body;
      host.appendChild(bar); }
    bar.style.display = scopeStack.length ? 'inline-flex' : 'none'; bar.replaceChildren(); if (!scopeStack.length) return;
    const btn = (t, fn) => { const b = document.createElement('button'); b.textContent = t; b.onclick = fn; b.style.whiteSpace = 'nowrap'; return b; };
    const short = (r) => { const parts = r.replace(/\/$/, '').split('/'); return parts.length > 2 ? '…/' + parts.slice(-2).join('/') : parts.join('/'); };
    const t = document.createElement('span'); t.textContent = '模块内：' + scopes.map(short).join(' + ');
    t.title = scopes.map(r => r.replace(/\/$/, '')).join(' + '); t.style.cssText = 'overflow:hidden;text-overflow:ellipsis;max-width:42vw';
    bar.append(btn('← 上一级', () => { if (!zooming) goBack(scopeStack.pop()); }), btn('整个项目', () => { scopeStack = []; setScope([''], false); }), t);
  }
  // ----2026-12-19 02:50 模块内导航放进顶部导航栏，不单独浮一块 PBE-27e
  // ----2026-12-19 02:20 双击时模块方框放大铺满大屏再画模块内部，返回时缩回 PBE-28s
  const modEl = (id) => document.querySelector(`#mods g.mod[data-id="${CSS.escape(id)}"]`);
  const stage = () => (document.getElementById('cv') || document.body).getBoundingClientRect();
  let zooming = false;
  function zoomFx(from, to, hue, mid) {
    zooming = true;
    const box = document.createElement('div');
    const place = (r) => Object.assign(box.style, { left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px' });
    box.style.cssText = `position:fixed;z-index:70;pointer-events:none;border:2px solid hsl(${hue} 70% 68%);border-radius:14px;` +
      `background:hsla(${hue},40%,20%,.55);transition:left .35s ease,top .35s ease,width .35s ease,height .35s ease,opacity .25s ease`;
    place(from); document.body.appendChild(box); box.getBoundingClientRect();
    place(to);
    setTimeout(() => { mid(); zooming = false; box.style.opacity = '0'; setTimeout(() => box.remove(), 260); }, 360);
  }
  function goBack(to) {
    const from = scopes;
    setScope(to, false);
    const g = [...groups.values()].find(x => x.prefixes.join('|') === from.join('|')), el = g && modEl(g.id);
    if (el && H.mode !== 'git') zoomFx(stage(), el.getBoundingClientRect(), CODE_HUE(g.id), () => {});
  }
  const CODE_HUE = (id) => { const el = modEl(id); return el ? (el.style.getPropertyValue('--mh') || 205) : 205; };
  window.PBOpenModule = (id) => {
    if (zooming) return;
    const g = groups.get(id); if (!g) return;
    const inside = collectPaths(lastSnap).map(clean).filter(p => g.prefixes.some(r => p.startsWith(r)) && modOf(p) === id);
    if (!inside.some(p => p.slice(g.root.length).includes('/'))) { H.say('这个模块里没有子目录了'); return; }
    const el = modEl(id);
    if (!el) { setScope(g.prefixes, true); return; }
    zoomFx(el.getBoundingClientRect(), stage(), CODE_HUE(id), () => setScope(g.prefixes, true));
  };
  addEventListener('keydown', e => { if (e.key === 'Escape' && scopeStack.length && !zooming) goBack(scopeStack.pop()); });
  // ----2026-12-19 02:20 双击时模块方框放大铺满大屏再画模块内部，返回时缩回 PBE-28e
  // ----2026-12-19 04:40 双击模块打开模块内大屏 PBE-27e
  const chatLock = (s) => s.self_host && s.self_host.effective ? '组织启用了自主持协作，大屏不能发言' : '';   // PB-105-9
  const chatRes = (r) => r.ok ? r.json() : { error: r.status === 429 ? 'rate' : r.status === 401 || r.status === 403 ? 'login' : r.status === 404 ? 'not_member' : 'off' };
  let stopped = false, denied = 0;
  async function poll() {
    if (stopped) return;
    try {
      const r = await fetch('/', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify({ op: 'board.live', org: ORG, ver: lastVer }) });
      // ----2026-12-19 04:10 偶发一次 403（读账户信息失败）就永久停止轮询，大屏不再更新 PBE-25s
      if (r.status === 404) { stopped = true; H.say('不再是团队成员，请回官网'); return; }
      if (r.status === 401 || r.status === 403) { if (++denied >= 30) { stopped = true; H.say('登录已失效，请回官网重新登录'); return; }
        H.say('暂时读不到账户信息，稍后重试…'); setTimeout(poll, 10000); return; }
      denied = 0;
      // ----2026-12-19 04:10 偶发一次 403（读账户信息失败）就永久停止轮询，大屏不再更新 PBE-25e
      if (r.ok) { const j = await r.json();
        if (j.snap) { lastSnap = j.snap; lastVer = j.ver || ''; apply(j.snap); }
        else if (j.same) { lastSnap.t = j.t; }                                // 没变：不重画
        else if (j.set && j.base === lastVer) {                              // 增量：整项替换、删除、列表末尾追加
          const s = Object.assign({}, lastSnap, j.set, { t: j.t });
          (j.del || []).forEach(k => { delete s[k]; });
          Object.entries(j.app || {}).forEach(([k, tail]) => { s[k] = (lastSnap[k] || []).concat(tail); });
          lastSnap = s; lastVer = j.ver; apply(s);
        } else lastVer = '';                                                  // 对不上就下次要整份
      }
      else H.say('连接中断，正在重试…');
    } catch (e) { const st=document.getElementById('liveState'); if(st)st.textContent='更新中断 · 重试中'; H.say('连接中断，正在重试…'); }
    setTimeout(poll, 2000);
  }
  addEventListener('load', () => {
    H = window.PBLiveHooks; if (!H) return;
    ['btnPostR', 'btnPost', 'btnClaim', 'btnIdle', 'btnWake', 'esave', 'ecommit'].forEach(id => { const e = document.getElementById(id); if (e) e.style.display = 'none'; });
    const lg = document.querySelector('.legend');
    if (lg) { const keep = [...lg.children].filter(x => x.querySelector('#lg1') || x.querySelector('i.r'));
      const help = document.createElement('span'); help.textContent = '滚轮缩放 · 中键拖动平移 · 拖框新建任务（Shift 可从任何地方起手）· 把自己拖进休息区表示去休息 · 领取、改范围、指派请用轻量客户端';
      lg.replaceChildren(...keep, help); }
    const fr = document.querySelector('.snav [data-p=friends]'); if (fr) fr.style.display = 'none';
    const info = document.querySelector('.preview-info');
    if (info) { info.replaceChildren(); const b = document.createElement('strong'); b.textContent = '实时大屏';
      const sp = document.createElement('span'); sp.textContent = `${TEAM} · 可聊天、新建任务`; const st = document.createElement('span'); st.id = 'liveState';
      info.append(b, sp, st); }
    if (window.PBChat) PBChat.init({ me: ME, chat: snap0.chat, locked: chatLock(snap0), api: {   // PB-105
      send: (ch, text, voice, img) => fetch('/', { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify({ op: 'board.chat', org: ORG, ch, text, voice, img }) }).then(chatRes),
      src: (h, thumb) => `/board/image/${ORG}/${h}` + (thumb ? '?thumb=1' : ''),   // PB-105-14
      upload: (blob, thumb, prog, task) => new Promise((ok) => {
        const x = new XMLHttpRequest(), tn = thumb ? thumb.size : 0;
        x.open('POST', `/board/image?org=${encodeURIComponent(ORG)}&thumb=${tn}${task ? '&task=1' : ''}`); x.setRequestHeader('X-CSRF-Token', csrf);
        x.upload.onprogress = (e) => { if (e.lengthComputable) prog(e.loaded / e.total); };
        x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (e) {}
          ok(x.status === 200 ? j : { error: x.status === 429 ? 'rate' : x.status === 413 ? 'too_big' : x.status === 401 || x.status === 403 ? 'login' : x.status === 404 ? 'not_member' : j.error || 'off' }); };
        x.onerror = () => ok({ error: 'off' });
        x.send(thumb ? new Blob([thumb, blob]) : blob);
      }),
      stt: (wav) => fetch('/board/stt?org=' + encodeURIComponent(ORG), { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'audio/wav', 'X-CSRF-Token': csrf }, body: wav }).then(chatRes) } });
    apply(snap0); finishPair(); setTimeout(poll, 2000);
  });
})();
