// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// PB-68 实时大屏第一版：页面自带一份快照（pbb.1），之后每 2 秒向官网要一次。
// 服务器只给原始数据；模块分组、成员状态、动画全在这里推导（PB-33-4）。只读。
'use strict';
(function () {
  const init = document.getElementById('pb-live-init');
  if (!init) return;
  const boot = JSON.parse(init.textContent);
  const snap0 = boot.snap, ORG = boot.org, TEAM = boot.team || '';
  const csrf = (document.querySelector('meta[name=csrf]') || {}).content || '';
  const REST_AFTER = 1800;   // 30 分钟没行动进休息区（PB-33-4 由页面计算）

  // ---------- 模块：按路径第一级目录分组 ----------
  const top = (p) => { p = String(p || '').replace(/^\/+/, ''); const i = p.search(/[\/*?\[]/); return i > 0 && p[i] === '/' ? p.slice(0, i) : ''; };
  const modId = (seg) => seg ? 'd-' + seg.replace(/[^A-Za-z0-9_.-]/g, '_') : 'root';
  const modOf = (p) => modId(top(p));
  function collectPaths(s) {
    const out = new Set(s.paths || []);
    (s.members || []).forEach(m => [...(m.files || []), ...(m.leases || []), ...(m.area || [])].forEach(p => out.add(p)));
    (s.tasks || []).forEach(t => (t.range || []).forEach(p => out.add(p)));
    return [...out].filter(p => typeof p === 'string' && p && !/[*?\[]/.test(p.split('/').pop() || ''));
  }
  const groups = new Map();
  collectPaths(snap0).forEach(p => {
    const seg = top(p), id = modId(seg);
    if (!groups.has(id)) groups.set(id, { id, name: seg || '根目录', kind: /^(docs?|设计手册|design|manual)$/i.test(seg) ? 'doc' : 'code', root: seg ? seg + '/' : '', files: [], work: [], smoke: { state: 'none', runs: [] } });
    const g = groups.get(id), rel = seg ? p.slice(seg.length + 1) : p;
    if (rel && !g.files.includes(rel)) g.files.push(rel);
  });
  if (!groups.size) groups.set('root', { id: 'root', name: '根目录（还没有改动）', kind: 'code', root: '', files: [], work: [], smoke: { state: 'none', runs: [] } });
  (snap0.members || []).forEach(m => (m.files || []).forEach(f => { const g = groups.get(modOf(f)); if (g) g.work.push(['x' + m.id, g.root ? f.slice(g.root.length) : f, m.intent || '']); }));
  window.PB_MODULES = { mods: [...groups.values()], edges: [] };
  window.PB_MANUALS = {};

  // ---------- git 树：只有挂接过的提交 ----------
  function repoOf(s) {
    const cs = (s.commits || []).slice().reverse();
    const commits = cs.map((c, i) => ({ h: c.id, parent: i ? cs[i - 1].id : null, msg: `${c.files} 个文件 +${c.add} −${c.del}`,
      author: 'x' + c.machine, when: new Date(c.t * 1000).toLocaleString(), files: {} }));
    if (!commits.length) commits.push({ h: '0000000', parent: null, msg: '还没有挂接的提交', author: '', when: '', files: {} });
    return { branches: { main: commits[commits.length - 1].h }, commits };
  }
  window.PB_REPO = repoOf(snap0);
  window.PB_LIVE = { org: ORG, team: TEAM };

  // ---------- 成员 ----------
  const cfgOf = (m) => m.appearance && m.appearance.hue != null ?
    PBAvatar.makeConfig('profile-' + m.appearance.style,{hue:m.appearance.hue}) : PBAvatar.makeConfig((m.account || '') + '/' + m.name, { sym: ['', '', '', '', (m.name || '?').slice(0, 1), ''], acc: [] });
  const now = () => Date.now() / 1000;
  function want(m, s) {
    const idle = !m.last_action || now() - m.last_action > REST_AFTER;
    if (!m.online || idle) return { state: 'rest' };
    const tk = (s.tasks || []).find(t => (t.members || []).includes(m.id));
    if (tk) return { state: 'box', task: tk.id, mod: modOf((tk.range || [])[0] || (m.files || [])[0]) };
    if ((m.files || []).length) return { state: 'orbit', mod: modOf(m.files[0]) };
    return { state: 'wander' };
  }
  window.PBLiveInit = (M, addMember) => {
    (snap0.members || []).forEach(m => {
      const w = want(m, snap0), k = 'x' + m.id;
      addMember(k, m.name, cfgOf(m), w.state === 'box' ? 'orbit' : w.state, { mod: groups.has(w.mod) ? w.mod : null, live: m });   // 任务在载入后由 apply 补上
    });
  };

  let H = null, lastSeq = {}, seenCommits = new Set((snap0.commits || []).map(c => c.id)), seenConf = new Set(), warnedMods = false;
  function applyTasks(s) {
    const T = H.TASKS, ids = new Set();
    (s.tasks || []).forEach(t => {
      ids.add(t.id);
      let x = T.find(y => y.id === t.id);
      if (!x) { x = { id: t.id }; T.push(x); }
      const range = [...new Set((t.range || []).map(modOf).filter(id => groups.has(id)))];
      Object.assign(x, { title: t.title, desc: t.desc || '', poster: 'x' + t.poster, claimer: (t.members || [])[0] ? 'x' + t.members[0] : null,
        state: (t.members || []).length ? 'claimed' : 'pending', range: range.length ? range : null, src: range.length ? 'manual' : 'none' });
    });
    for (let i = T.length - 1; i >= 0; i--) if (!ids.has(T[i].id)) { if (T[i].el) T[i].el.remove(); T.splice(i, 1); }
  }
  function applyMembers(s) {
    const M = H.M, ids = new Set();
    (s.members || []).forEach(m => {
      const k = 'x' + m.id; ids.add(k);
      if (!M[k]) { H.addMember(k, m.name, cfgOf(m), 'wander', { live: m }); H.initAvatar(M[k]); M[k].arrive = true; }
      const a = M[k], w = want(m, s);
      a.live = m; a.tagText = m.intent ? m.intent.slice(0, 16) : '';
      if (w.state === 'rest') {
        if (a.state !== 'rest') { if (a.task) H.leaveTask(a); a.task = null; a.carry = null; H.ensureSlot(a); a.state = 'rest'; a.offline = true; a.arrive = true; }
      } else {
        if (a.state === 'rest') { H.dropSlot(a); a.offline = false; a.arrive = true; }
        const mod = groups.has(w.mod) ? w.mod : null;
        if (w.mod && !groups.has(w.mod) && !warnedMods) { warnedMods = true; H.toast('出现了新的目录，刷新页面可以看到新模块'); }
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
      const a = H.M['x' + c.machine];
      if (a && window.pbFloatStat) window.pbFloatStat({ add: c.add, del: c.del }, a.g);   // PB-62
    });
  }
  function applyConflicts(s) {
    (s.conflicts || []).forEach(c => {
      const key = c.path + '|' + c.early + '|' + c.assignee;
      if (seenConf.has(key)) return; seenConf.add(key);
      const a = H.M['x' + c.early], b = H.M['x' + c.assignee];
      H.toast(`冲突：${c.path}（${a ? a.name : '?'} 与 ${b ? b.name : '?'} 改到同一行，正在协商）`);
    });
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
    const ask = `请帮我接入逑比德协作板：从 https://github.com/liketocood345/quibit-board 下载 pb 客户端（CLI / MCP），` +
      `先阅读 skill/quibit-board/SKILL.md，然后替我执行 pb login <我的邮箱> 登录并登记本机，` +
      `再在当前项目里运行 python -m pb init --server wss://quibit.work/pbg --region ${region} 接入团队「${TEAM}」（团队 ID ${ORG}）。`;
    hint = document.createElement('div');
    hint.style.cssText = 'position:fixed;left:50%;top:42%;transform:translate(-50%,-50%);max-width:min(560px,86vw);z-index:50;' +
      'background:rgba(10,14,20,.92);border:1px solid rgba(120,200,255,.35);border-radius:12px;padding:16px 18px;color:#dfe8f0;font-size:14px;line-height:1.7';
    const p = document.createElement('div');
    p.textContent = (empty ? '团队里还什么都没有。' : '第一次来这个团队？') + '让你的 AI agent 下载 pb 客户端（CLI / MCP），阅读其中的 skill，替你登录、登记本机并接入。';
    const c = document.createElement('div');
    c.style.cssText = 'margin-top:10px;padding:8px 10px;border-radius:8px;background:rgba(255,255,255,.06);font-size:12px;color:#b9c7d3;user-select:all;word-break:break-all';
    c.textContent = ask;
    const b = document.createElement('button'); b.type = 'button'; b.textContent = '复制给 agent';
    b.style.cssText = 'margin-top:10px;padding:6px 12px;border-radius:8px;border:1px solid rgba(120,200,255,.5);background:transparent;color:#9fd6ff;font-size:13px;cursor:pointer';
    b.addEventListener('click', async () => { try { await navigator.clipboard.writeText(ask); b.textContent = '已复制'; } catch (e) { b.textContent = '请手动选中复制'; } });
    const x = document.createElement('button'); x.type = 'button'; x.textContent = '知道了';
    x.style.cssText = b.style.cssText + ';margin-left:8px;border-color:rgba(255,255,255,.25);color:#b9c7d3';
    x.addEventListener('click', () => { try { localStorage.setItem(KEY, '1'); } catch (e) {} hint.remove(); hint = null; dismissed = true; });
    hint.append(p, c, b, x); document.body.appendChild(hint);
  }
  function apply(s) {
    let badge = document.getElementById('poolNotice');
    if (!badge) {
      badge=document.createElement('aside'); badge.id='poolNotice';
      badge.style.cssText='position:fixed;bottom:12px;right:12px;z-index:80;color:#c9ecff;background:#15283d;padding:8px 14px;border-radius:8px;pointer-events:none';
      document.body.appendChild(badge);
    }
    const notices=[];
    if(s.pool_until>now()) notices.push('流量池已满，下次补充时间 '+new Date(s.pool_until*1000).toLocaleString());
    if(s.gift && now()-s.gift[2]<60) notices.push(s.gift[0]+' 往团队资金池贡献 '+s.gift[1]+' 积分');
    badge.textContent=notices.join(' · '); badge.hidden=!notices.length;
    emptyHint(s);
    applyTasks(s); applyMembers(s); applyCommits(s); applyConflicts(s);
    H.renderTasks(); H.renderRanges();
    const n = (s.members || []).filter(m => m.online).length;
    const st = document.getElementById('liveState'); if (st) st.textContent = `${n} 台在线 · ${new Date(s.t * 1000).toLocaleTimeString()} 更新`;
  }
  let stopped = false;
  async function poll() {
    if (stopped) return;
    try {
      const r = await fetch('/', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify({ op: 'board.live', org: ORG }) });
      if (r.status === 401 || r.status === 403 || r.status === 404) { stopped = true; H.say('登录已失效或不再是团队成员，请回官网重新登录'); return; }
      if (r.ok) { const j = await r.json(); if (j.snap) apply(j.snap); }
      else H.say('连接中断，正在重试…');
    } catch (e) { H.say('连接中断，正在重试…'); }
    setTimeout(poll, 2000);
  }
  addEventListener('load', () => {
    H = window.PBLiveHooks; if (!H) return;
    ['btnPostR', 'btnPost', 'btnClaim', 'btnIdle', 'btnWake', 'esave', 'ecommit'].forEach(id => { const e = document.getElementById(id); if (e) e.style.display = 'none'; });
    const lg = document.querySelector('.legend');
    if (lg) { const keep = [...lg.children].filter(x => x.querySelector('#lg1') || x.querySelector('i.r'));
      const help = document.createElement('span'); help.textContent = '滚轮缩放 · 中键拖动平移 · 只读：领取、改范围、指派请用轻量客户端';
      lg.replaceChildren(...keep, help); }
    const fr = document.querySelector('.snav [data-p=friends]'); if (fr) fr.style.display = 'none';
    const info = document.querySelector('.preview-info');
    if (info) { info.replaceChildren(); const b = document.createElement('strong'); b.textContent = '实时大屏';
      const sp = document.createElement('span'); sp.textContent = `${TEAM} · 第一版只读`; const st = document.createElement('span'); st.id = 'liveState';
      info.append(b, sp, st); }
    apply(snap0); setTimeout(poll, 2000);
  });
})();
