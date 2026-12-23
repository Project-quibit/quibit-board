// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// 大屏聊天（PB-105、PBE-49）：侧栏对面贴底的小栏，只有输入框、发送、^ 三个元素；消息在上方直接弹字。
// 频道是全局加每个工作区，自己的工作区高亮；能发图片（超过 50 MB 先在浏览器里压缩），双击放大；空输入框长按说话。
'use strict';
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const MAX = 500, MAX_REC = 60, LH = 20, IMG_MAX = 50 * 1024 * 1024, SMALL = 512 * 1024, ANIM_SMALL = 3 * 1024 * 1024, PER_MSG = 4;
  const ICON_SEND = '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M3.4 20.4 21 12 3.4 3.6 3.4 10.2 15 12 3.4 13.8Z" fill="currentColor"/></svg>';
  const ICON_MORE = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M6 15l6-6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const NOTE = '全队可见，保存 7 天';

  const root = el('div'), log = el('div', 'clog'), tip = el('div', 'ctip'), pick = el('div', 'cpick'), bar = el('div', 'cbar');
  const box = el('textarea', 'cbox'), send = el('button', 'csend'), more = el('button', 'cmore'), file = el('input');
  root.id = 'chatbar';
  log.setAttribute('aria-live', 'polite'); log.setAttribute('aria-label', '聊天消息');
  tip.setAttribute('role', 'status'); pick.setAttribute('role', 'listbox'); pick.setAttribute('aria-label', '选择频道'); pick.hidden = true;
  box.rows = 1; box.maxLength = MAX; box.setAttribute('aria-label', '聊天输入框，空的时候长按说话');
  send.type = more.type = 'button'; send.innerHTML = ICON_SEND; more.innerHTML = ICON_MORE;
  send.setAttribute('aria-label', '发送'); send.title = '发送（回车）';
  file.type = 'file'; file.accept = 'image/*,.svg'; file.multiple = true; file.hidden = true;
  bar.append(box, send, more); root.append(log, pick, tip, bar, file);
  document.body.append(root);
  const light = el('div', 'clight'), lightImg = el('img'), lightVid = el('video'), lightCap = el('div', 'clcap');
  light.hidden = true; light.setAttribute('role', 'dialog'); light.setAttribute('aria-label', '查看图片'); light.append(lightImg, lightVid, lightCap);
  lightVid.hidden = true; lightVid.controls = true; lightVid.playsInline = true; lightVid.onclick = (e) => e.stopPropagation();
  document.body.append(light);

  let S = { channels: [], msgs: {} }, me = '', cur = null, api = null, locked = '', busy = false, drawn = '', shownIds = new Set(), first = true;
  let open = false; try { open = localStorage.getItem('pb-chat-open') === '1'; } catch (e) {}
  let atts = [], voiced = false, rec = null, note = '', noteBad = false, noteTimer = 0, pickIdx = 0;
  const mineCh = (c) => c && c.who.some(w => w.a === me);
  const chOf = (ch) => S.channels.find(c => c.ch === ch);
  const fullName = (c) => !c || c.ch === 'all' ? '全局' : c.globs.map(g => g.replace(/\/\*\*$/, '')).join('、');
  const short = (c) => { const n = fullName(c); return n.length > 14 ? n.slice(0, 13) + '…' : n; };
  const mb = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
  function when(t) {
    const d = new Date(t * 1000), p = (x) => String(x).padStart(2, '0'), hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
    return d.toDateString() === new Date().toDateString() ? hm : `${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
  }
  function say(t, bad, ms) {
    note = t || ''; noteBad = !!bad; clearTimeout(noteTimer);
    if (t && ms) noteTimer = setTimeout(() => { note = ''; drawTip(); }, ms);
    drawTip();
  }

  // ---------- 消息：[频道]人：内容 ----------
  function imgNode(m, x) {
    if (/^video\//.test(x.k)) {                       // PBE-54：任务附件里的视频
      const v = el('span', 'cl-chip', `▶ 视频 ${mb(x.b)}`);
      v.tabIndex = 0; v.title = '双击播放'; v.ondblclick = () => zoom(x, v);
      v.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); zoom(x, v); } };
      return v;
    }
    const anim = /gif|webp|png/.test(x.k), px = (x.w || 0) * (x.ht || 0);
    const raw = x.b <= SMALL && px <= 16e6 || anim && x.b <= ANIM_SMALL && px <= 16e6 || x.k === 'image/svg+xml' && x.b <= SMALL;
    let n;
    if (raw || x.p) {
      n = el('img', 'cl-img'); n.alt = '图片'; n.loading = 'lazy'; n.decoding = 'async'; n.src = api.src(x.h, !raw);
      if (x.w && x.ht) n.style.aspectRatio = `${x.w} / ${x.ht}`;
    } else n = el('span', 'cl-chip', `[图片 ${mb(x.b)}]`);
    n.tabIndex = 0; n.title = `双击放大 · ${mb(x.b)}`;
    n.ondblclick = () => zoom(x, n);
    n.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); zoom(x, n); } };
    return n;
  }
  function msgNode(m) {
    const c = chOf(m.ch), d = el('div', 'cl-m' + (m.a === me ? ' me' : '')), lab = el('button', 'cl-ch' + (mineCh(c) ? ' mine' : ''), `[${short(c)}]`);
    lab.type = 'button'; lab.title = '发到这个频道：' + fullName(c);
    lab.onclick = () => { cur = m.ch; drawTip(); box.focus(); };
    const st = m.to ? `已交给 ${m.got} / 共 ${m.to} 位的 agent` : '没有人接收这个频道';
    d.title = `${when(m.t)}${m.voice ? ' · 语音' : ''} · ${st}`;
    d.append(lab, el('b', 'cl-n', m.n), document.createTextNode('：'));
    if (m.text) d.append(el('span', 'cl-t', m.text));
    (m.img || []).forEach(x => d.append(imgNode(m, x)));
    if (!shownIds.has(m.id) && !first) d.classList.add('new');
    return d;
  }
  function all() {
    const out = [];
    for (const c of S.channels) for (const m of S.msgs[c.ch] || []) out.push(Object.assign({ ch: c.ch }, m));
    return out.sort((a, b) => a.id - b.id).slice(-100);
  }
  function drawLog(force) {
    const ms = all(), key = JSON.stringify([open, ms.map(m => [m.id, m.got, m.to]), S.channels.map(c => [c.ch, c.who.length])]);
    if (!force && key === drawn) return;
    drawn = key;
    log.classList.toggle('open', open); log.classList.remove('clamp');
    if (open) {
      const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
      log.replaceChildren(...(ms.length ? ms.map(msgNode) : [el('div', 'cl-m cl-empty', '还没有消息。')]));
      if (stick || force) log.scrollTop = log.scrollHeight;
    } else {
      log.replaceChildren(...ms.slice(-2).map(msgNode));        // 最新两条；超过 4 行只留最新一条，再长就截断
      if (ms.length > 1 && log.scrollHeight > 4 * LH + 2) log.replaceChildren(msgNode(ms[ms.length - 1]));
      if (log.scrollHeight > 4 * LH + 2) log.classList.add('clamp');
    }
    ms.forEach(m => shownIds.add(m.id)); first = false;
    more.setAttribute('aria-label', open ? '收起，只看最新消息' : '显示更多消息'); more.title = more.getAttribute('aria-label');
    more.classList.toggle('on', open); more.setAttribute('aria-expanded', String(open));
    document.documentElement.style.setProperty('--chath', root.offsetHeight + 'px');
  }
  more.onclick = () => { open = !open; try { localStorage.setItem('pb-chat-open', open ? '1' : '0'); } catch (e) {} drawLog(true); };

  // ---------- 提示行：发到 [频道] · 图片 · 全队可见 ----------
  function drawTip() {
    const c = chOf(cur), active = root.contains(document.activeElement) || box.value || atts.length || note || rec || busy || !pick.hidden;
    tip.hidden = !active;
    box.placeholder = locked || (rec ? (rec.live ? `正在听 ${rec.s || 0} 秒，松开结束` : '正在打开麦克风…') : `发到 [${short(c)}]，长按说话`);
    box.classList.toggle('rec', !!rec);
    box.disabled = !!locked;
    send.disabled = !!locked || busy || !!rec || atts.some(a => a.state !== 'ready') || !(box.value.trim() || atts.length);
    if (!active) return;
    const to = el('button', 'ct-ch' + (mineCh(c) ? ' mine' : ''), `[${short(c)}]`), pic = el('button', 'ct-pic', '图片');
    to.type = pic.type = 'button'; to.title = '换频道'; pic.title = '选图片；也可以粘贴或拖进来';
    to.onclick = () => togglePick(); pic.onclick = () => file.click();
    [to, pic].forEach(b => b.onmousedown = (e) => e.preventDefault());   // 点按钮不让输入框失去焦点
    const row = el('div', 'ct-row');
    row.append('发到 ', to, ' · ', pic, ' · ', el('span', noteBad ? 'ct-n bad' : 'ct-n', note || NOTE));
    const parts = [row];
    if (atts.length) {
      const strip = el('div', 'ct-atts');
      atts.forEach(a => {
        const w = el('span', 'ct-att');
        if (a.url) { const i = el('img'); i.src = a.url; i.alt = ''; w.append(i); }
        w.append(el('small', '', a.state === 'ready' ? (a.from ? `已从 ${mb(a.from)} 压到 ${mb(a.blob.size)}` : mb(a.blob.size)) : a.state));
        const x = el('button', 'ct-x', '×'); x.type = 'button'; x.setAttribute('aria-label', '去掉这张图'); x.onmousedown = (e) => e.preventDefault();
        x.onclick = () => { if (a.url) URL.revokeObjectURL(a.url); atts = atts.filter(y => y !== a); a.dead = true; drawTip(); };
        w.append(x); strip.append(w);
      });
      parts.push(strip);
    }
    tip.replaceChildren(...parts);
    document.documentElement.style.setProperty('--chath', root.offsetHeight + 'px');
  }
  root.addEventListener('focusin', () => drawTip());
  root.addEventListener('focusout', () => setTimeout(() => { if (!root.contains(document.activeElement)) { closePick(); drawTip(); } }, 0));

  // ---------- 换频道：点 [频道]，或在空输入框里打 [ ----------
  function choices() {
    const q = (box.value.match(/^[\[【](.*)$/s) || [])[1];
    const list = S.channels.map(c => ({ c, name: fullName(c) }));
    return q == null || pick.dataset.by === 'click' ? list : list.filter(x => x.name.toLowerCase().includes(q.trim().toLowerCase()));
  }
  function drawPick() {
    const list = choices();
    if (!list.length) { pick.hidden = true; return; }
    pickIdx = Math.max(0, Math.min(pickIdx, list.length - 1));
    pick.replaceChildren(...list.map(({ c, name }, i) => {
      const b = el('button', 'cp-o' + (mineCh(c) ? ' mine' : '') + (i === pickIdx ? ' on' : '') + (c.ch === cur ? ' cur' : ''));
      b.type = 'button'; b.setAttribute('role', 'option'); b.setAttribute('aria-selected', String(i === pickIdx));
      b.append(el('b', '', `[${name}]`), el('small', '', c.ch === 'all' ? '所有人' : c.who.map(w => w.n).join('、')));
      if (mineCh(c)) b.append(el('i', '', '我在这里'));
      b.onmousedown = (e) => e.preventDefault(); b.onclick = () => choose(c);
      return b;
    }));
    pick.hidden = false;
  }
  function togglePick() { if (!pick.hidden) closePick(); else { pick.dataset.by = 'click'; pickIdx = 0; drawPick(); } drawTip(); }
  function closePick() { pick.hidden = true; delete pick.dataset.by; }
  function choose(c) {
    cur = c.ch; if (/^[\[【]/.test(box.value) && pick.dataset.by !== 'click') box.value = '';
    closePick(); drawTip(); box.focus(); grow();
  }

  // ---------- 输入 ----------
  function grow() { box.style.height = 'auto'; box.style.height = Math.min(box.scrollHeight, 4 * LH + 12) + 'px'; }
  box.oninput = () => {
    if (!box.value.trim()) voiced = false;
    if (/^[\[【]/.test(box.value) && !box.value.includes('\n')) { delete pick.dataset.by; drawPick(); } else if (pick.dataset.by !== 'click') closePick();
    grow(); drawTip();
  };
  box.onkeydown = (e) => {
    e.stopPropagation();                               // 大屏的快捷键不抢输入框的按键
    if (!pick.hidden) {
      const list = choices();
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); pickIdx = (pickIdx + (e.key === 'ArrowDown' ? 1 : list.length - 1)) % list.length; drawPick(); return; }
      if ((e.key === 'Enter' || e.key === 'Tab') && !e.isComposing && list[pickIdx]) { e.preventDefault(); choose(list[pickIdx].c); return; }
      if (e.key === 'Escape') { e.preventDefault(); closePick(); drawTip(); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); doSend(); }
  };

  const ERR = { rate: '发得太快了，过一会儿再发', too_long: `最多 ${MAX} 字`, empty: '没有内容可以发', bad_channel: '这个工作区已经没人了，换个频道',
    self_host: '组织启用了自主持协作，大屏不能发言', not_member: '不再是团队成员', busy: '服务器正忙，过几秒再试', off: '暂时不可用，请稍后再试',
    stt_empty: '没听清，再说一次或直接打字', login: '登录已失效，请回官网重新登录', bad_image: '这张图打不开或格式不支持', too_big: '图片太大',
    full_team: '团队这 7 天的图片已满 2 GB', disk: '服务器空间不够，暂时不能发图' };
  const why = (e) => ERR[e] || '没有成功，请重试';
  async function doSend() {
    const text = box.value.trim();
    if (send.disabled || !api || !(text || atts.length)) return;
    busy = true; drawTip();
    try {
      const hashes = [];
      for (let i = 0; i < atts.length; i++) {
        const a = atts[i];
        if (!a.hash) {
          const r = await api.upload(a.blob, a.thumb, (p) => say(`正在上传 ${atts.length > 1 ? (i + 1) + '/' + atts.length + ' · ' : ''}${Math.round(p * 100)}%`));
          if (!r || !r.ok) throw r && r.error || 'off';
          a.hash = r.hash;
        }
        hashes.push(a.hash);
      }
      say('正在发送…');
      const r = await api.send(cur, text, voiced, hashes);
      if (!r || !r.ok) throw r && r.error || 'off';
      box.value = ''; voiced = false; atts.forEach(a => a.url && URL.revokeObjectURL(a.url)); atts = []; grow();
      say(r.to === 0 ? '已发送，但现在这个频道没有人接收' : '已发送', r.to === 0, 3000);
    } catch (e) { say(why(typeof e === 'string' ? e : 'off'), true); }
    busy = false; drawTip(); box.focus();
  }
  send.onclick = doSend;

  // ---------- 图片：选、粘贴、拖进来；超过 50 MB 先压缩（PB-105-14） ----------
  const isImg = (f) => f && (/^image\//.test(f.type) || /\.svg$/i.test(f.name || ''));
  function addFiles(list) {
    const fs = [...list].filter(isImg);
    if (!fs.length || locked) return;
    const room = PER_MSG - atts.length;
    for (const f of fs.slice(0, Math.max(0, room))) {
      const a = { state: '准备中…', from: 0, blob: f, thumb: null, url: '' };
      atts.push(a); prepare(a, f);
    }
    if (fs.length > room) say(`一条最多 ${PER_MSG} 张`, true, 3000);
    drawTip(); box.focus();
  }
  async function prepare(a, f) {
    try {
      if (f.size > IMG_MAX) {
        a.state = '正在压缩…'; drawTip();
        const out = await shrink(f, (t) => { a.state = t; drawTip(); });
        if (a.dead) return;
        a.from = f.size; a.blob = out;
      }
      a.url = URL.createObjectURL(a.blob);
      if (a.blob.size > SMALL) a.thumb = await preview(a.blob).catch(() => null);
      a.state = 'ready';
    } catch (e) {
      if (typeof e !== 'string') console.warn('chat image', e);
      atts = atts.filter(x => x !== a);
      say(typeof e === 'string' ? e : '这张图打不开或压缩失败', true, 6000);
    }
    drawTip();
  }
  // PBE-56-3：任务附件的准备，压缩和预览图与聊天相同；视频不压缩
  async function prepTask(f, progress) {
    if (/^video\//.test(f.type) || /\.(mp4|webm|mov|m4v)$/i.test(f.name || '')) {
      if (f.size > IMG_MAX) throw '视频超过 50 MB，请先压到 50 MB 以内';
      return { blob: f, thumb: null };
    }
    if (!isImg(f)) throw '只能带图片、GIF 或视频';
    const blob = f.size > IMG_MAX ? await shrink(f, progress) : f;
    return { blob, thumb: blob.size > SMALL ? await preview(blob).catch(() => null) : null };
  }
  file.onchange = () => { addFiles(file.files); file.value = ''; };
  box.addEventListener('paste', (e) => { const fs = e.clipboardData && e.clipboardData.files; if (fs && fs.length && [...fs].some(isImg)) { e.preventDefault(); addFiles(fs); } });
  root.addEventListener('dragover', (e) => { if (e.dataTransfer && [...e.dataTransfer.types].includes('Files')) { e.preventDefault(); root.classList.add('drop'); } });
  root.addEventListener('dragleave', () => root.classList.remove('drop'));
  root.addEventListener('drop', (e) => { root.classList.remove('drop'); if (e.dataTransfer && e.dataTransfer.files.length) { e.preventDefault(); addFiles(e.dataTransfer.files); } });

  async function decode(blob) {                        // 位图用 createImageBitmap；SVG 等走 <img>
    try { return await createImageBitmap(blob); } catch (e) {}
    const url = URL.createObjectURL(blob), im = new Image();
    try { im.src = url; await im.decode(); return im; } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
  }
  const canvas = (w, h) => typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(w, h) : Object.assign(document.createElement('canvas'), { width: w, height: h });
  const toBlob = (cv, type, q) => cv.convertToBlob ? cv.convertToBlob({ type, quality: q }) : new Promise(r => cv.toBlob(r, type, q));
  async function preview(blob) {                       // 预览图：256 像素以内，64 KB 以内
    const src = await decode(blob), w = src.width || src.naturalWidth, h = src.height || src.naturalHeight;
    for (const [side, q] of [[256, .7], [192, .6], [128, .5]]) {
      const k = Math.min(1, side / Math.max(w, h)), cv = canvas(Math.max(1, Math.round(w * k)), Math.max(1, Math.round(h * k)));
      cv.getContext('2d').drawImage(src, 0, 0, cv.width, cv.height);
      const b = await toBlob(cv, 'image/webp', q) || await toBlob(cv, 'image/jpeg', q);
      if (b && b.size <= 64 * 1024) return b;
    }
    return null;
  }
  async function shrink(f, progress) {
    let animated = false, dec = null;
    if ('ImageDecoder' in window && f.type && f.type !== 'image/svg+xml') {
      try {
        dec = new ImageDecoder({ data: f.stream(), type: f.type });
        await dec.tracks.ready; await dec.completed;
        animated = dec.tracks.selectedTrack.animated && dec.tracks.selectedTrack.frameCount > 1;
      } catch (e) { dec = null; }
    }
    if (!animated && f.type === 'image/gif') throw '这个浏览器压不了动图，请换 Chrome 或 Edge';
    return animated ? shrinkAnim(dec, progress) : shrinkStatic(f, progress);
  }
  async function shrinkStatic(f, progress) {
    let src; try { src = await decode(f); } catch (e) { throw '图片太大，浏览器打不开'; }
    const w = src.width || src.naturalWidth, h = src.height || src.naturalHeight;
    let scale = Math.min(1, 16383 / Math.max(w, h));
    for (let i = 0; i < 9; i++) {
      progress(`正在压缩 ${i + 1}…`);
      const q = [.9, .82][i] || .75, cv = canvas(Math.max(1, Math.round(w * scale)), Math.max(1, Math.round(h * scale)));
      let b = null;
      try { cv.getContext('2d').drawImage(src, 0, 0, cv.width, cv.height); b = await toBlob(cv, 'image/webp', q); } catch (e) {}
      if (b && b.type !== 'image/webp') b = await toBlob(cv, 'image/jpeg', q);
      if (!b) { scale *= .7; continue; }                 // 画布超出浏览器上限
      if (b.size <= IMG_MAX) return b;
      if (q === .75) scale *= Math.sqrt(IMG_MAX / b.size) * .92;
    }
    throw '压不到 50 MB 以内';
  }
  // 动图：逐帧解码，每帧编成 WebP，再拼成 WebP 动图（RIFF：VP8X + ANIM + 每帧一个 ANMF）
  async function chunks(blob) {
    const b = new Uint8Array(await blob.arrayBuffer()), out = [];
    for (let i = 12; i + 8 <= b.length;) {
      const id = String.fromCharCode(...b.subarray(i, i + 4)), n = b[i + 4] | b[i + 5] << 8 | b[i + 6] << 16 | b[i + 7] << 24;
      // ----2026-12-20 18:50 每帧只能带 ALPH/VP8/VP8L，带了 ICCP 浏览器就整张解不开 PBE-49-8s
      if (id === 'ALPH' || id === 'VP8 ' || id === 'VP8L') out.push(b.subarray(i, i + 8 + n + (n & 1)));
      // ----2026-12-20 18:50 每帧只能带 ALPH/VP8/VP8L，带了 ICCP 浏览器就整张解不开 PBE-49-8e
      i += 8 + n + (n & 1);
    }
    return out;
  }
  const u24 = (v) => [v & 255, v >> 8 & 255, v >> 16 & 255], u32 = (v) => [v & 255, v >> 8 & 255, v >> 16 & 255, v >>> 24 & 255];
  const chunk = (id, parts) => { const n = parts.reduce((s, p) => s + p.length, 0); return [new Uint8Array([...id].map(c => c.charCodeAt(0)).concat(u32(n))), ...parts, ...(n & 1 ? [new Uint8Array(1)] : [])]; };
  async function shrinkAnim(dec, progress) {
    const tr = dec.tracks.selectedTrack, n = tr.frameCount, f0 = (await dec.decode({ frameIndex: 0 })).image;
    const w = f0.displayWidth, h = f0.displayHeight; f0.close();
    let scale = Math.min(1, 16383 / Math.max(w, h)), step = 1;
    const pc = canvas(1, 1); pc.getContext('2d').fillRect(0, 0, 1, 1);
    const probe = await toBlob(pc, 'image/webp', .8);
    if (!probe || probe.type !== 'image/webp') throw '这个浏览器压不了动图，请换 Chrome 或 Edge';
    for (let round = 0; round < 7; round++) {
      const sw = Math.max(1, Math.round(w * scale)), sh = Math.max(1, Math.round(h * scale)), cv = canvas(sw, sh), g = cv.getContext('2d');
      const frames = []; let total = 0, over = false;
      for (let i = 0; i < n; i++) {
        const { image } = await dec.decode({ frameIndex: i }), dur = Math.max(10, Math.round((image.duration || 100000) / 1000));
        if (i % step) { frames[frames.length - 1].dur += dur; image.close(); continue; }   // 抽掉的帧把时间并给前一帧
        g.clearRect(0, 0, sw, sh); g.drawImage(image, 0, 0, sw, sh); image.close();
        const parts = await chunks(await toBlob(cv, 'image/webp', .75));
        total += parts.reduce((s, p) => s + p.length, 24);
        frames.push({ parts, dur });
        if (i % 10 === 0) progress(`正在压缩动图 ${i + 1}/${n}`);
        if (total > IMG_MAX * 1.02) { over = true; break; }
      }
      if (!over) {
        const body = [...chunk('VP8X', [new Uint8Array([0x12, 0, 0, 0, ...u24(sw - 1), ...u24(sh - 1)])]), ...chunk('ANIM', [new Uint8Array([0, 0, 0, 0, 0, 0])])];
        for (const fr of frames) body.push(...chunk('ANMF', [new Uint8Array([0, 0, 0, 0, 0, 0, ...u24(sw - 1), ...u24(sh - 1), ...u24(fr.dur), 0x02]), ...fr.parts]));
        const size = body.reduce((s, p) => s + p.length, 4), out = new Blob([new Uint8Array([82, 73, 70, 70, ...u32(size)]), new Uint8Array([87, 69, 66, 80]), ...body], { type: 'image/webp' });
        if (out.size <= IMG_MAX) { dec.close(); return out; }
      }
      const r = Math.sqrt(IMG_MAX / Math.max(total * (over ? n / Math.max(1, frames.length * step) : 1), 1)) * .9;
      if (scale * r < .25 && n / step > 2) step *= 2; else scale *= r;
    }
    dec.close();
    throw '压不到 50 MB 以内';
  }

  // ---------- 放大看图：双击 ----------
  let lastFocus = null;
  function zoom(x, from) {
    lastFocus = from; light.hidden = false; lightImg.removeAttribute('style'); lightImg.alt = '图片';
    const vid = /^video\//.test(x.k); lightVid.hidden = !vid; lightImg.hidden = vid;
    light.setAttribute('aria-label', vid ? '播放视频' : '查看图片');
    if (vid) {
      lightCap.textContent = `视频 ${mb(x.b)} · 点空白或按 Esc 关闭`;
      lightVid.onerror = () => { lightCap.textContent = '这个浏览器放不了这种视频 · 点空白关闭'; };
      lightVid.src = api.src(x.h, false); lightVid.play().catch(() => {});
      light.tabIndex = -1; light.focus(); return;
    }
    lightCap.textContent = `正在加载原图 ${mb(x.b)}…`;
    lightImg.onload = () => {
      const w = lightImg.naturalWidth || x.w || 480, h = lightImg.naturalHeight || x.ht || 480, vw = innerWidth * .92, vh = innerHeight * .86;
      const k = Math.min(vw / w, vh / h, x.k === 'image/svg+xml' ? Infinity : Math.max(1, 480 / Math.max(w, h)));   // 小图也放大
      lightImg.style.width = Math.round(w * k) + 'px'; lightImg.style.height = Math.round(h * k) + 'px';
      lightCap.textContent = `原图 ${mb(x.b)} · 点一下或按 Esc 关闭`;
    };
    lightImg.onerror = () => { lightCap.textContent = '原图打不开 · 点一下关闭'; };
    lightImg.src = api.src(x.h, false);
    light.tabIndex = -1; light.focus();
  }
  function unzoom() { light.hidden = true; lightImg.removeAttribute('src'); lightVid.onerror = null; lightVid.pause(); lightVid.removeAttribute('src'); lightVid.load(); if (lastFocus) lastFocus.focus(); }
  light.onclick = unzoom;
  light.onkeydown = (e) => { if (e.key === 'Escape' || e.key === 'Enter' && e.target !== lightVid) { e.preventDefault(); e.stopPropagation(); unzoom(); } };

  // ---------- 语音：空输入框长按，松开结束 → 16 kHz 单声道 WAV → 本站识别 → 填进输入框 ----------
  async function wav(blob) {
    const ac = new AudioContext();
    let src; try { src = await ac.decodeAudioData(await blob.arrayBuffer()); } finally { ac.close(); }
    const n = Math.min(Math.ceil(src.duration * 16000), MAX_REC * 16000);
    if (n < 4800) return null;                         // 不到 0.3 秒
    const oc = new OfflineAudioContext(1, n, 16000), s = oc.createBufferSource();
    s.buffer = src; s.connect(oc.destination); s.start();
    const f = (await oc.startRendering()).getChannelData(0), b = new DataView(new ArrayBuffer(44 + n * 2));
    const str = (o, t) => [...t].forEach((c, i) => b.setUint8(o + i, c.charCodeAt(0)));
    str(0, 'RIFF'); b.setUint32(4, 36 + n * 2, true); str(8, 'WAVEfmt '); b.setUint32(16, 16, true); b.setUint16(20, 1, true); b.setUint16(22, 1, true);
    b.setUint32(24, 16000, true); b.setUint32(28, 32000, true); b.setUint16(32, 2, true); b.setUint16(34, 16, true); str(36, 'data'); b.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) b.setInt16(44 + i * 2, Math.max(-1, Math.min(1, f[i])) * 32767, true);
    return new Blob([b], { type: 'audio/wav' });
  }
  let holdTimer = 0, holding = false, holdAt = null;
  async function startRec() {
    if (!api.stt) { say('演示页不录音；正式大屏里长按说话，松开后转成文字填进来', true, 5000); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) { say('这个浏览器不支持录音，请打字', true, 5000); return; }
    rec = { live: false }; drawTip();
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { rec = null; say(e.name === 'NotFoundError' ? '没有找到麦克风' : '没有麦克风权限，请在浏览器里允许', true, 6000); return; }
    if (!holding) { stream.getTracks().forEach(t => t.stop()); rec = null; say('麦克风已打开，再长按一次说话', false, 4000); return; }
    const parts = [], r = new MediaRecorder(stream), t0 = Date.now();
    r.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
    r.onstop = async () => {
      clearInterval(rec.tick); stream.getTracks().forEach(t => t.stop()); rec = null; busy = true; say('正在转成文字…');
      try {
        const w = await wav(new Blob(parts, { type: r.mimeType }));
        const j = w ? await api.stt(w) : { error: 'stt_empty' };
        if (j && j.text) { box.value = (box.value ? box.value.replace(/\s*$/, '') + ' ' : '') + j.text; box.value = box.value.slice(0, MAX); voiced = true; say('看一下文字，改好再发送', false, 4000); }
        else say(why(j && (j.error === 'empty' ? 'stt_empty' : j.error)), true, 5000);
      } catch (e) { say(why('off'), true, 5000); }
      busy = false; grow(); drawTip(); box.focus();
    };
    rec = { live: true, s: 0, stop: () => { if (r.state !== 'inactive') r.stop(); },
      tick: setInterval(() => { rec.s = Math.floor((Date.now() - t0) / 1000); drawTip(); if (rec.s >= MAX_REC) rec.stop(); }, 250) };
    r.start(); drawTip();
  }
  function release() {
    holding = false; clearTimeout(holdTimer);
    if (rec && rec.stop) rec.stop();
  }
  box.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || box.value || locked || busy || rec || !api) return;
    holding = true; holdAt = [e.clientX, e.clientY];
    holdTimer = setTimeout(() => { if (holding) startRec(); }, 400);
  });
  box.addEventListener('pointermove', (e) => { if (holding && !rec && holdAt && Math.hypot(e.clientX - holdAt[0], e.clientY - holdAt[1]) > 8) { holding = false; clearTimeout(holdTimer); } });
  addEventListener('pointerup', release); addEventListener('pointercancel', release); addEventListener('blur', release);
  box.addEventListener('contextmenu', (e) => { if (!box.value) e.preventDefault(); });   // 手机上长按空框不弹菜单

  function draw(force) {
    if (!chOf(cur)) {                                  // 第一次，或这个工作区没人了：回到自己的工作区
      const own = S.channels.find(c => c.ch !== 'all' && mineCh(c));
      cur = own ? own.ch : 'all';
    }
    drawLog(force); drawTip();
    if (!pick.hidden) drawPick();
  }
  addEventListener('resize', () => drawLog(true));

  window.PBChat = {
    init(o) { me = o.me; api = o.api; S = o.chat || S; locked = o.locked || ''; draw(true); },
    prep: prepTask, mb,
    upload: (blob, thumb, prog) => api.upload(blob, thumb, prog, true),
    media: (x) => imgNode(null, x),                   // PBE-54：任务卡片借用图片和视频的显示
    update(chat, lock) { if (chat) S = chat; locked = lock || ''; draw(); },
  };
  if (!document.getElementById('pb-live-init')) {      // Live Demo：只在本页模拟，不录音、不发出、不上传（PBE-49-9）
    const t = Date.now() / 1000, W = (a, n) => ({ a, n }), m = (id, a, n, text, ago, got, to, extra) => Object.assign({ id, a, n, text, voice: false, t: t - ago, got, to }, extra);
    const face = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><path d="M32 4 56 18v28L32 60 8 46V18Z" fill="#0f2a27" stroke="#7fe0d0" stroke-width="3"/><circle cx="23" cy="29" r="4" fill="#e6eaee"/><circle cx="41" cy="29" r="4" fill="#e6eaee"/><path d="M22 40q10 8 20 0" fill="none" stroke="#f2c94c" stroke-width="3.5" stroke-linecap="round"/></svg>');
    const local = { demo1: face };
    const demo = {
      channels: [{ ch: 'all', globs: ['**'], who: [] }, { ch: 'ui', globs: ['launcher/**', 'ui/**'], who: [W('me', '我'), W('a', '成员甲')] },
        { ch: 'infer', globs: ['tha4/**', 'mocap/**'], who: [W('b', '成员乙'), W('c', 'Mika')] }, { ch: 'ship', globs: ['docs/**'], who: [W('d', '成员丁')] }],
      msgs: { all: [m(1, 'd', '成员丁', '今晚八点出测试包，没收尾的先别合并 🚀', 5400, 5, 5)],
        ui: [m(2, 'a', '成员甲', '启动器的托盘图标我来改，你先别动那个文件。', 1500, 1, 1), m(3, 'me', '我', '好，我做设置页。', 1380, 1, 1, { voice: true })],
        infer: [m(4, 'c', 'Mika', '动捕掉帧查到了，是缓存没清', 600, 1, 1, { img: [{ h: 'demo1', w: 64, ht: 64, b: 620, k: 'image/svg+xml', p: false }] })] } };
    let id = 10, up = 0; const copy = () => JSON.parse(JSON.stringify(demo));
    window.PBChat.init({ me: 'me', chat: copy(), api: {
      src: (h) => local[h] || '',
      upload: async (blob, thumb, prog) => { for (let p = 0; p <= 1; p += .25) { prog(p); await new Promise(r => setTimeout(r, 120)); } const h = 'up' + (++up); local[h] = URL.createObjectURL(blob); local[h + 'b'] = blob; return { ok: true, hash: h }; },
      send: async (ch, text, voice, img) => {
        const to = ch === 'all' ? 5 : demo.channels.find(c => c.ch === ch).who.filter(w => w.a !== 'me').length;
        const x = m(++id, 'me', '我', text, 0, 0, to, { voice: !!voice, img: (img || []).map(h => ({ h, w: 0, ht: 0, b: local[h + 'b'] ? local[h + 'b'].size : 0, k: local[h + 'b'] ? local[h + 'b'].type : '', p: false })) });
        x.t = Date.now() / 1000; (demo.msgs[ch] = demo.msgs[ch] || []).push(x);
        setTimeout(() => window.PBChat.update(copy()), 50);
        setTimeout(() => { x.got = to; window.PBChat.update(copy()); }, 2500);
        return { ok: true, to };
      } } });
  }
})();
