// Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
// Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

// 大屏聊天框（PB-105、PBE-49）：全局加每个工作区一个频道，自己的工作区高亮；文字或语音输入，经对方的 agent 转达。
'use strict';
(function () {
  const pane = document.getElementById('p-chat'), tab = document.querySelector('.snav [data-p=chat]');
  if (!pane || !tab) return;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const MAX = 500, MAX_REC = 60;
  const chans = el('div', 'cch'), list = el('div', 'cms'), form = el('div', 'cin'), box = el('textarea'), tip = el('div', 'ctip');
  const mic = el('button', 'cmic', '语音'), send = el('button', 'csend', '发送'), row = el('div', 'crow');
  chans.setAttribute('role', 'tablist'); chans.setAttribute('aria-label', '聊天频道');
  list.setAttribute('aria-live', 'polite');
  box.rows = 2; box.maxLength = MAX; box.setAttribute('aria-label', '消息');
  mic.type = send.type = 'button'; tip.setAttribute('role', 'status');
  const NOTE = '全队可见，保存 7 天。由对方的 agent 转达给本人。';
  row.append(mic, tip, send); form.append(box, row); pane.append(chans, list, form);

  let S = { channels: [], msgs: {} }, me = '', cur = null, api = null, locked = '', store = '', busy = false, drawn = '';
  let seen = {};
  const last = (ch) => { const m = S.msgs[ch] || []; return m.length ? m[m.length - 1].id : 0; };
  const mineCh = (c) => c.who.some(w => w.a === me);
  const label = (c) => c.ch === 'all' ? '全局' : c.globs.map(g => g.replace(/\/\*\*$/, '')).join('、');
  const unread = (ch) => (S.msgs[ch] || []).filter(m => m.id > (seen[ch] || 0) && m.a !== me).length;
  const visible = () => pane.classList.contains('on') && !document.body.classList.contains('fold') && !document.hidden;
  function say(t, bad) { tip.textContent = t || NOTE; tip.classList.toggle('bad', !!bad); }
  function read(ch) {
    if ((seen[ch] || 0) >= last(ch)) return;
    seen[ch] = last(ch);
    if (store) try { localStorage.setItem(store, JSON.stringify(seen)); } catch (e) {}
  }
  function badge() {
    const n = S.channels.reduce((a, c) => a + unread(c.ch), 0);
    if (n) { tab.dataset.n = n > 99 ? '99+' : n; tab.setAttribute('aria-label', `聊天，${n} 条未读`); }
    else { delete tab.dataset.n; tab.removeAttribute('aria-label'); }
  }
  function when(t) {
    const d = new Date(t * 1000), p = (x) => String(x).padStart(2, '0'), hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
    return d.toDateString() === new Date().toDateString() ? hm : `${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
  }
  function draw(force) {
    if (!S.channels.some(c => c.ch === cur)) {        // 第一次打开，或这个工作区没人了：回到自己的工作区
      const own = S.channels.find(c => c.ch !== 'all' && mineCh(c));
      cur = own ? own.ch : 'all'; force = true;
    }
    if (visible()) read(cur);
    const key = JSON.stringify([cur, S, seen, locked]);
    badge();
    if (!force && key === drawn) return;
    drawn = key;
    chans.replaceChildren(...S.channels.map(c => {
      const b = el('button', 'cc' + (c.ch === cur ? ' on' : '') + (mineCh(c) ? ' mine' : '')), n = unread(c.ch);
      b.type = 'button'; b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(c.ch === cur));
      b.append(el('b', '', label(c)));
      if (mineCh(c)) b.append(el('i', '', '我在这里'));
      if (n) b.append(el('em', '', String(n)));
      const who = c.who.map(w => w.n).join('、');
      b.append(el('small', '', c.ch === 'all' ? '所有人' : who)); b.title = (c.ch === 'all' ? '全局：所有人' : c.globs.join('、')) + (who ? '\n在这里：' + who : '');
      b.onclick = () => { cur = c.ch; draw(true); list.scrollTop = list.scrollHeight; };
      return b;
    }));
    const stick = force || list.scrollHeight - list.scrollTop - list.clientHeight < 40;
    const ms = S.msgs[cur] || [];
    list.replaceChildren(...(ms.length ? ms.map(m => {
      const d = el('div', 'cm' + (m.a === me ? ' me' : '')), st = m.to ? `已交给 ${m.got} / 共 ${m.to} 位的 agent` : '没有人接收这个频道';
      d.append(el('small', '', m.n + (m.voice ? ' · 语音' : '')), el('div', 'ct', m.text), el('small', '', `${when(m.t)} · ${st}`));
      return d;
    }) : [el('div', 'note', '这个频道还没有消息。')]));
    if (stick) list.scrollTop = list.scrollHeight;
    const c = S.channels.find(x => x.ch === cur);
    box.placeholder = locked || `发到 ${c ? label(c) : '全局'}`;
    box.disabled = !!locked; buttons();
  }
  function buttons() { send.disabled = !!locked || busy || !!rec || !box.value.trim(); mic.disabled = !!locked || busy; }

  const ERR = { rate: '发得太快了，过一会儿再发', too_long: `最多 ${MAX} 字`, empty: '没有文字可以发', bad_channel: '这个工作区已经没人了，换个频道',
    self_host: '组织启用了自主持协作，大屏不能发言', not_member: '不再是团队成员', busy: '语音识别正忙，过几秒再试', off: '语音识别暂时不可用，请打字',
    stt_empty: '没听清，再说一次或直接打字', login: '登录已失效，请回官网重新登录' };
  const why = (e) => ERR[e] || '没有成功，请重试';
  let voiced = false;
  async function doSend() {
    const text = box.value.trim(); if (!text || busy || rec || locked || !api) return;
    busy = true; buttons(); say('正在发送…');
    try {
      const r = await api.send(cur, text, voiced);
      if (r && r.ok) { box.value = ''; voiced = false; say('已发送'); setTimeout(() => say(), 2500); } else say(why(r && r.error), true);
    } catch (e) { say(why(), true); }
    busy = false; buttons(); box.focus();
  }
  send.onclick = doSend;
  box.oninput = () => { if (!box.value.trim()) voiced = false; buttons(); };
  box.onkeydown = (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); doSend(); } e.stopPropagation(); };

  // ---------- 语音：录音 → 16 kHz 单声道 WAV → 本站识别 → 填进输入框 ----------
  let rec = null;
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
  async function start() {
    if (!api.stt) { say('演示页不录音；正式大屏里说完会转成文字填进来', true); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) { say('这个浏览器不支持录音，请打字', true); return; }
    let stream;
    busy = true; buttons();
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { say(e.name === 'NotFoundError' ? '没有找到麦克风' : '没有麦克风权限，请在浏览器里允许', true); busy = false; buttons(); return; }
    busy = false;
    const parts = [], r = new MediaRecorder(stream), t0 = Date.now();
    const stop = () => { if (r.state !== 'inactive') r.stop(); };
    r.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
    r.onstop = async () => {
      clearInterval(rec.tick); stream.getTracks().forEach(t => t.stop()); rec = null; busy = true;
      mic.textContent = '语音'; mic.classList.remove('rec'); buttons(); say('正在转成文字…');
      try {
        const w = await wav(new Blob(parts, { type: r.mimeType }));
        const j = w ? await api.stt(w) : { error: 'stt_empty' };
        if (j && j.text) {
          box.value = (box.value ? box.value.replace(/\s*$/, '') + ' ' : '') + j.text; box.value = box.value.slice(0, MAX);
          voiced = true; say('看一下文字，改好再发送');
        } else say(why(j && (j.error === 'empty' ? 'stt_empty' : j.error)), true);
      } catch (e) { say(why('off'), true); }
      busy = false; buttons(); box.focus();
    };
    rec = { stop, tick: setInterval(() => {
      const s = Math.floor((Date.now() - t0) / 1000); mic.textContent = `停止 ${s} 秒`; if (s >= MAX_REC) stop();
    }, 250) };
    mic.textContent = '停止 0 秒'; mic.classList.add('rec'); say('正在录音，说完点停止'); buttons(); r.start();
  }
  mic.onclick = () => { if (rec) rec.stop(); else if (api) start(); };
  tab.addEventListener('click', () => { draw(true); list.scrollTop = list.scrollHeight; });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) draw(); });

  window.PBChat = {
    init(o) {
      me = o.me; api = o.api; store = o.store || '';
      let old = null; if (store) try { old = JSON.parse(localStorage.getItem(store) || 'null'); } catch (e) {}
      seen = old && typeof old === 'object' ? old : {};
      S = o.chat || S;
      if (!old) S.channels.forEach(c => { seen[c.ch] = last(c.ch); });   // 第一次进来，以前的不算未读
      say(); this.update(o.chat, o.locked);
    },
    update(chat, lock) { if (chat) S = chat; locked = lock || ''; draw(); },
  };
  say();
  if (!document.getElementById('pb-live-init')) {      // Live Demo：只在本页模拟（PBE-49-6）
    const t = Date.now() / 1000, W = (a, n) => ({ a, n }), m = (id, a, n, text, ago, got, to, voice) => ({ id, a, n, text, voice: !!voice, t: t - ago, got, to });
    const demo = {
      channels: [{ ch: 'all', globs: ['**'], who: [] }, { ch: 'ui', globs: ['launcher/**', 'ui/**'], who: [W('me', '我'), W('a', '成员甲')] },
        { ch: 'infer', globs: ['tha4/**', 'mocap/**'], who: [W('b', '成员乙'), W('c', 'Mika')] }, { ch: 'ship', globs: ['docs/**'], who: [W('d', '成员丁')] }],
      msgs: { all: [m(1, 'd', '成员丁', '今晚八点出测试包，没收尾的先别合并。', 5400, 5, 5)],
        ui: [m(2, 'a', '成员甲', '启动器的托盘图标我来改，你先别动那个文件。', 1500, 1, 1), m(3, 'me', '我', '好，我做设置页。', 1380, 1, 1, true)],
        infer: [m(4, 'c', 'Mika', '动捕掉帧查到了，是缓存没清。', 600, 1, 1)] } };
    let id = 10; const copy = () => JSON.parse(JSON.stringify(demo));
    window.PBChat.init({ me: 'me', chat: copy(), api: { send: async (ch, text) => {
      const to = ch === 'all' ? 5 : demo.channels.find(c => c.ch === ch).who.filter(w => w.a !== 'me').length;
      const x = m(++id, 'me', '我', text, 0, 0, to); x.t = Date.now() / 1000; (demo.msgs[ch] = demo.msgs[ch] || []).push(x);
      setTimeout(() => window.PBChat.update(copy()), 50);
      setTimeout(() => { x.got = to; window.PBChat.update(copy()); }, 2500);
      return { ok: true };
    } } });
  }
})();
