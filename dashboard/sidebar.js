// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// 侧栏导航（PB-34）：任务 / 手册 / 文件 / 历史；完全展开为轻量编辑器（PB-36）
// 依赖 index.html 里的全局：$、div、M、PBAvatar；数据来自 repo-data.js、manual-data.js
'use strict';
const R = window.PB_REPO, MAN = window.PB_MANUALS;
const byH = Object.fromEntries(R.commits.map(c => [c.h, c]));
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
let memo = {};
function stateAt(h) { if (!h) return {}; if (memo[h]) return memo[h]; const c = byH[h]; return (memo[h] = Object.assign({}, stateAt(c.parent), c.files)); }
function chain(head) { const out = []; let h = head; while (h) { out.push(byH[h]); h = byH[h].parent; } return out; }
const headState = () => stateAt(R.branches.main);
const lastFor = (pred) => chain(R.branches.main).find(c => Object.keys(c.files).some(pred));
const MAN_FILES = Object.fromEntries(Object.entries(MAN).map(([k, v]) => [v.file, k]));
let draft = {}, steps = 0;
window.pbWebSteps = () => steps;

// ---------- 导航 ----------
let pane = 'tasks';
function showPane(name) {
  pane = name;
  document.querySelectorAll('.snav button[data-p]').forEach(b => b.classList.toggle('on', b.dataset.p === name));
  document.querySelectorAll('#taskbar .pane').forEach(p => p.classList.toggle('on', p.id === 'p-' + name));
}
document.querySelectorAll('.snav button[data-p]').forEach(b => b.onclick = () => {
  showPane(b.dataset.p);
  if (b.dataset.p === 'manual') renderManualList();
  if (b.dataset.p === 'files') renderFiles('');
  if (b.dataset.p === 'hist') renderHist('main', null);
});
window.showPane = showPane;
const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
function backLink(label, fn) { const a = node('a', 'back', '← ' + label); a.href = '#'; a.onclick = (e) => { e.preventDefault(); fn(); }; return a; }
function miniAv(k) { const d = node('span', 'mav'); const m = M[k]; if (m) d.appendChild(PBAvatar.render(m.cfg, {})); return d; }
const who = (k) => (M[k] ? M[k].name : k);

// ---------- 手册 ----------
function renderManualList() {
  const p = $('p-manual'); p.replaceChildren(node('div', 'ph', '手册'));
  Object.entries(MAN).forEach(([k, v]) => {
    const r = node('div', 'row'); r.appendChild(node('b', '', `${v.title}（${k}）`)); r.appendChild(node('small', '', `${v.entries.length} 个条目 · ${v.file}`));
    r.onclick = () => renderManualDoc(k); p.appendChild(r);
  });
  p.appendChild(node('div', 'note', '示例项目 EasyVtuberStudio 的文档，按二级标题切成条目。'));
}
function renderManualDoc(k) {
  const v = MAN[k], p = $('p-manual'); p.replaceChildren(backLink('全部手册', renderManualList), node('div', 'ph', `${v.title}（${k}）`));
  v.entries.forEach(e => { const r = node('div', 'row'); r.appendChild(node('b', 'mono', e.id)); r.appendChild(node('span', '', ' ' + e.title)); r.onclick = () => renderEntry(k, e.id); p.appendChild(r); });
}
function renderEntry(k, id) {
  showPane('manual');
  const v = MAN[k], e = v.entries.find(x => x.id === id), p = $('p-manual');
  p.replaceChildren(backLink(v.title, () => renderManualDoc(k)), node('div', 'ph', `${e.id} ${e.title}`));
  const body = node('div', 'md'); body.innerHTML = md(e.body); p.appendChild(body); p.scrollTop = 0;
}
// PBE-38：实时大屏读到的手册正文（note=true 时是一句说明，不按 Markdown 渲染）
window.openDocText = (file, head, text, note) => {
  showPane('manual'); const p = $('p-manual');
  p.replaceChildren(node('div', 'ph', file), node('div', 'ph', head));
  if (note) p.appendChild(node('div', 'note', text)); else { const body = node('div', 'md'); body.innerHTML = md(text); p.appendChild(body); }
  p.scrollTop = 0;
  if (document.body.classList.contains('fold')) { document.body.classList.remove('fold'); dispatchEvent(new Event('resize')); }   // 侧栏收起时展开
};
window.openEntry = (k, id) => { if (MAN[k] && MAN[k].entries.some(e => e.id === id)) { renderEntry(k, id); return true; } return false; };
function inline(s) {
  return esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/~~(.+?)~~/g, '<s>$1</s>').replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\b(CM|BH|TQ|UD|AL|PP)-(\d+)/g, (m, d, n) => (MAN[d] && MAN[d].entries.some(x => x.id === `${d}-${n}`)) ? `<a class="ref" data-k="${d}" data-id="${d}-${n}">${m}</a>` : m);
}
// 极简 Markdown：先整体转义，再只插入自己的标签，所以正文里的 HTML 不会被解析
function md(src) {
  const lines = src.split('\n'), out = [];
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (/^\s*\|/.test(l)) {
      const rows = []; while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]); i--;
      const cells = rows.filter(r => !/^\s*\|[\s:|-]+\|\s*$/.test(r)).map(r => r.trim().replace(/^\||\|$/g, '').split('|'));
      out.push('<table>' + cells.map((c, ri) => '<tr>' + c.map(x => `<${ri ? 'td' : 'th'}>${inline(x.trim())}</${ri ? 'td' : 'th'}>`).join('') + '</tr>').join('') + '</table>');
    } else if (/^#+ /.test(l)) out.push(`<h5>${inline(l.replace(/^#+ /, ''))}</h5>`);
    else if (/^\s*([-*]|\d+(-\d+)?\.)\s/.test(l)) { const ind = l.match(/^\s*/)[0].length; const m = l.trim().match(/^([-*]|\d+(?:-\d+)?\.)\s(.*)$/); out.push(`<div class="li" style="padding-left:${10 + ind * 6}px"><span class="bu">${m[1] === '-' || m[1] === '*' ? '·' : esc(m[1])}</span>${inline(m[2])}</div>`); }
    else if (!l.trim()) out.push('<div class="sp"></div>');
    else out.push(`<p>${inline(l.trim())}</p>`);
  }
  return out.join('');
}
$('taskbar').addEventListener('click', (e) => { const a = e.target.closest('a.ref'); if (a) { e.preventDefault(); renderEntry(a.dataset.k, a.dataset.id); } });

// ---------- 文件（GitHub 同款列表） ----------
function crumbs(path, onClick) {
  const c = node('div', 'crumb'); const parts = path.split('/').filter(Boolean);
  const a0 = node('a', '', '仓库根'); a0.href = '#'; a0.onclick = (e) => { e.preventDefault(); onClick(''); }; c.appendChild(a0);
  parts.forEach((p, i) => { c.appendChild(document.createTextNode(' / ')); const a = node('a', '', p); a.href = '#'; const to = parts.slice(0, i + 1).join('/') + '/'; a.onclick = (e) => { e.preventDefault(); onClick(to); }; c.appendChild(a); });
  return c;
}
function allPaths() { return Object.keys(headState()).concat(Object.keys(MAN_FILES)); }
function renderFiles(dir) {
  showPane('files');
  const p = $('p-files'); p.replaceChildren(node('div', 'ph', 'main · 文件'), crumbs(dir, renderFiles));
  const kids = new Map();
  allPaths().filter(x => x.startsWith(dir)).forEach(x => { const rest = x.slice(dir.length), i = rest.indexOf('/'); if (i < 0) kids.set(rest, 'f'); else kids.set(rest.slice(0, i), 'd'); });
  const names = [...kids.keys()].sort((a, b) => (kids.get(a) === kids.get(b) ? a.localeCompare(b) : kids.get(a) === 'd' ? -1 : 1));
  const tb = node('div', 'ftable');
  names.forEach(n => {
    const isDir = kids.get(n) === 'd', full = dir + n + (isDir ? '/' : '');
    const c = isDir ? lastFor(q => q.startsWith(full)) : (MAN_FILES[full] ? null : lastFor(q => q === full));
    const r = node('div', 'frow'); r.appendChild(node('span', 'ic ' + (isDir ? 'd' : 'f')));
    r.appendChild(node('span', 'fn', n)); r.appendChild(node('span', 'fm', c ? c.msg : (MAN_FILES[full] ? '手册（同步自设计手册）' : ''))); r.appendChild(node('span', 'ft', c ? c.when : ''));
    r.onclick = () => (isDir ? renderFiles(full) : openFilePath(full)); tb.appendChild(r);
  });
  p.appendChild(tb);
}
function codeTable(text) {
  const t = node('div', 'code'); text.replace(/\n$/, '').split('\n').forEach((l, i) => { const r = node('div', 'cl'); r.appendChild(node('span', 'ln', String(i + 1))); r.appendChild(node('span', 'tx', l)); t.appendChild(r); }); return t;
}
function openFilePath(path) {
  if (MAN_FILES[path]) { showPane('manual'); renderManualDoc(MAN_FILES[path]); return; }
  const st = headState();
  if (!(path in st)) { renderFiles(path.endsWith('/') ? path : path.replace(/[^/]*$/, '')); return; }
  showPane('files'); viewing = path;
  const dir = path.replace(/[^/]*$/, ''), p = $('p-files'), c = lastFor(q => q === path);
  p.replaceChildren(node('div', 'ph', 'main · 文件'), crumbs(dir, renderFiles));
  const h = node('div', 'fhead'); h.appendChild(miniAv(c.author)); h.appendChild(node('span', '', `${who(c.author)}：${c.msg} · ${c.h} · ${c.when}`)); p.appendChild(h);
  const bar = node('div', 'fbtn');
  const be = node('button', '', '编辑'); be.onclick = () => openEditor(path); const bh = node('button', '', '历史'); bh.onclick = () => renderHist('main', path);
  if (st[path] != null) bar.appendChild(be); bar.appendChild(bh); p.appendChild(bar);
  if (draft[path] != null) p.appendChild(node('div', 'note', '这个文件有网页编辑器保存的步，还没提交，下方显示的是已提交的版本。'));
  p.appendChild(st[path] == null ? node('div', 'note', '二进制文件，只读，不显示内容。') : codeTable(st[path]));
}
window.openFilePath = openFilePath;
let viewing = null;   // PB-52-13：侧栏「文件」里正在看的文件；展开为编辑器时直接打开它

// ---------- 历史与 diff ----------
function renderHist(branch, path) {
  showPane('hist');
  const p = $('p-hist'); p.replaceChildren(node('div', 'ph', '提交历史'));
  const sw = node('div', 'fbtn');
  Object.keys(R.branches).forEach(b => { const x = node('button', b === branch ? 'on' : '', b); x.onclick = () => renderHist(b, path); sw.appendChild(x); });
  p.appendChild(sw);
  if (path) { const f = node('div', 'note', '只看：' + path + '  '); const a = backLink('全部', () => renderHist(branch, null)); f.appendChild(a); p.appendChild(f); }
  chain(R.branches[branch]).filter(c => !path || path in c.files).forEach(c => {
    const r = node('div', 'hrow'); r.appendChild(miniAv(c.author));
    const t = node('div', 'ht'); t.appendChild(node('b', '', c.msg)); t.appendChild(node('small', '', `${who(c.author)} · ${c.when}`)); r.appendChild(t);
    r.appendChild(node('span', 'mono hh', c.h)); r.onclick = () => renderCommit(c.h, branch); p.appendChild(r);
  });
}
function diffLines(a, b) {
  const A = a.replace(/\n$/, '').split('\n'), B = b.replace(/\n$/, '').split('\n');
  if (a === '') A.length = 0; if (b === '') B.length = 0;
  const n = A.length, m = B.length, dp = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const ops = []; let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && A[i] === B[j]) { ops.push([' ', i + 1, j + 1, A[i]]); i++; j++; }
    else if (j < m && (i >= n || dp[i][j + 1] >= dp[i + 1][j])) { ops.push(['+', '', j + 1, B[j]]); j++; }
    else { ops.push(['-', i + 1, '', A[i]]); i++; }
  }
  return ops;
}
function renderDiff(path, before, after) {
  const box = node('div', 'diff');
  const head = node('div', 'dh'); head.appendChild(node('span', 'mono', path)); box.appendChild(head);
  if (before === null || after === null) { box.appendChild(node('div', 'note', '二进制文件已改动')); return box; }
  const ops = diffLines(before || '', after || ''), keep = ops.map(() => false);
  ops.forEach((o, i) => { if (o[0] !== ' ') for (let k = Math.max(0, i - 3); k <= Math.min(ops.length - 1, i + 3); k++) keep[k] = true; });
  const add = ops.filter(o => o[0] === '+').length, del = ops.filter(o => o[0] === '-').length;
  head.appendChild(node('span', 'stat', ` +${add} −${del}`));
  let gap = false;
  ops.forEach((o, i) => {
    if (!keep[i]) { if (!gap) { box.appendChild(node('div', 'dl gap', '⋯')); gap = true; } return; }
    gap = false;
    const r = node('div', 'dl ' + (o[0] === '+' ? 'add' : o[0] === '-' ? 'del' : ''));
    r.appendChild(node('span', 'ln', String(o[1]))); r.appendChild(node('span', 'ln', String(o[2]))); r.appendChild(node('span', 'sg', o[0])); r.appendChild(node('span', 'tx', o[3]));
    box.appendChild(r);
  });
  return box;
}
function renderCommit(h, branch) {
  showPane('hist');
  const c = byH[h], p = $('p-hist'), before = stateAt(c.parent);
  p.replaceChildren(backLink('提交历史', () => renderHist(branch || 'main', null)), node('div', 'ph', c.msg));
  const meta = node('div', 'fhead'); meta.appendChild(miniAv(c.author)); meta.appendChild(node('span', '', `${who(c.author)} · ${c.when} · ${c.h}${c.parent ? ' ← ' + c.parent : '（首次提交）'}`)); p.appendChild(meta);
  Object.entries(c.files).forEach(([path, after]) => p.appendChild(renderDiff(path, path in before ? before[path] : '', after)));
  p.scrollTop = 0;
}
window.openCommit = (h) => renderCommit(h, Object.keys(R.branches).find(b => chain(R.branches[b]).some(c => c.h === h)) || 'main');

// ---------- 轻量编辑器（侧栏完全展开） ----------
let epath = null;
$('expand').onclick = () => {
  const on = !document.body.classList.contains('ex');
  document.body.classList.toggle('ex', on);
  $('expand').textContent = on ? '⤡ 收起' : '⤢';
  $('expand').title = on ? '收起，回到大屏' : '展开为轻量编辑器';
  if (on) {
    const st = headState(), filesOpen = $('p-files').classList.contains('on');
    const want = filesOpen && viewing && st[viewing] != null ? viewing : epath || Object.keys(st).find(x => st[x] != null);
    renderTree(); showPane('editor'); if (want && want !== epath) openEditor(want);
  }
  else {
    showPane('tasks');
    if (matchMedia('(max-width:760px)').matches) setFold(true);
    for (const stat of pendingStats.splice(0)) floatStat(stat, M[stat.author]?.g);
  }
};
function renderTree() {
  const t = $('etree'); t.replaceChildren(node('div', 'ph', '文件'));
  const st = headState(); let lastDir = null;
  Object.keys(st).sort().forEach(pth => {
    const dir = pth.replace(/[^/]*$/, '');
    if (dir !== lastDir) { t.appendChild(node('div', 'edir', dir || '/')); lastDir = dir; }
    const r = node('div', 'efile' + (pth === epath ? ' on' : '') + (draft[pth] != null ? ' dirty' : ''), pth.slice(dir.length) + (st[pth] == null ? '（二进制）' : ''));
    if (st[pth] != null) r.onclick = () => openEditor(pth); else r.classList.add('ro');
    t.appendChild(r);
  });
}
function gutter() { const n = $('etext').value.split('\n').length; $('egut').textContent = Array.from({ length: n }, (_, i) => i + 1).join('\n'); }
function openEditor(path) {
  if (!document.body.classList.contains('ex')) $('expand').click();
  epath = path; $('epath').textContent = path;
  $('etext').value = draft[path] != null ? draft[path] : headState()[path];
  gutter(); renderTree(); showPane('editor'); $('emsg').textContent = '';
}
$('etext').addEventListener('input', gutter);
$('etext').addEventListener('scroll', () => { $('egut').scrollTop = $('etext').scrollTop; });
$('etext').addEventListener('keydown', (e) => { if (e.key === 'Tab') { e.preventDefault(); const t = e.target, s = t.selectionStart; t.setRangeText('  ', s, t.selectionEnd, 'end'); gutter(); } });
$('esave').onclick = () => {
  if (!epath) return;
  draft[epath] = $('etext').value; steps++; renderTree();
  $('emsg').textContent = `已保存为一步：refs/pb/<区域>/web-我/wip，第 ${steps} 步，未提交`;
  if (window.onWebSteps) window.onWebSteps();
};
// PB-62：以提交前的版本为基准，跨文件合计，保存草稿不计数。
const pendingStats = [];
window.pbFloatStat = (stat, parent) => floatStat(stat, parent);   // PB-68：实时大屏用
function floatStat(stat, parent) {
  if (!parent) return;
  const index = parent.querySelectorAll('.commitStat').length;
  const line = mk('text', {class:'commitStat', 'text-anchor':'middle', y:-29-index*18}, parent);
  mk('tspan', {fill:'#80ecad'}, line).textContent = '+' + stat.add;
  mk('tspan', {fill:'#ff938c', dx:7}, line).textContent = '-' + stat.del;
  const anim = line.animate([{opacity:1},{opacity:1,offset:.72},{opacity:0,transform:reduce?'none':'translateY(-32px)'}],
                            {duration:2100,easing:'ease-out'});
  anim.onfinish = () => line.remove();
}
function recordStats(commit, before) {
  const stat = {author:commit.author,add:0,del:0};
  for (const [path,after] of Object.entries(commit.files)) {
    if (typeof after !== 'string' || before[path] === null) continue;
    for (const [op] of diffLines(before[path] || '',after)) {
      if (op === '+') stat.add++;
      if (op === '-') stat.del++;
    }
  }
  if (!document.body.classList.contains('ex')) return floatStat(stat,M[stat.author]?.g);
  pendingStats.push(stat);
  const host = $('commitAuthor');
  host.replaceChildren(miniAv(stat.author));
  const badge = mk('svg',{width:90,height:40,viewBox:'-45 -42 90 40'},host);
  floatStat(stat,badge);
  $('emsg').textContent += '  +' + stat.add + ' -' + stat.del;
}
$('ecommit').onclick = () => {
  const st = headState(), files = {};
  Object.entries(draft).forEach(([p, v]) => { if (v !== st[p]) files[p] = v; });
  if (!Object.keys(files).length) { $('emsg').textContent = '没有和已提交版本不同的改动'; return; }
  const h = Math.floor(Math.random() * 0xfffffff).toString(16).padStart(7, '0');
  const c = { h, parent: R.branches.main, msg: '网页编辑：' + Object.keys(files).map(p => p.split('/').pop()).join('、'), author: 'me', when: '刚刚', files };
  R.commits.push(c); byH[h] = c; R.branches.main = h; draft = {}; steps = 0; renderTree();
  $('emsg').textContent = `已模拟提交 ${h}，作者「我」，可在「历史」查看 diff`;
  recordStats(c, st);
  if (window.onWebSteps) window.onWebSteps();
};
