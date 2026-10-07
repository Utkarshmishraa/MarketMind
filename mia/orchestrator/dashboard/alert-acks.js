"use strict";
// T-283 / D-25: server-side alert acknowledge + snooze, and the calendar-driven session mode in the page header.
// Display state only: nothing here approves, sends, orders or hides an alert. A snoozed alert is only dimmed and a
// CRITICAL alert has no snooze control (the server refuses one as well). Server text is written with textContent only.
// ideas-view.js adopts hooks #1-#3 of docs/designs/T-283-hooks.md: its rows carry data-group-id / data-event-type, it calls
// MIA_ALERT_ACKS.ack(groupId, meta) itself and reads isAckedGroup / isSnoozed, and this file fires "mia-alert-acks" when the
// server state changes so the badge counts and tab title repaint. Rows WITHOUT data-group-id (an older ideas-view) still work
// through event delegation and the row-text key, as before. Acknowledgements are decorated onto rows on a timer (no DOM observers).
(() => {
  const BASE = '/api/orchestrator';
  const POLL_MS = 15000, DECORATE_MS = 2000, MODE_MS = 30000;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const istDay = () => { try { return new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}); } catch { return ''; } };
  const source = () => (window.matchMedia && window.matchMedia('(max-width: 700px)').matches ? 'phone' : 'desktop');

  const style = document.createElement('style');
  style.textContent = '.alert-row.is-snoozed{opacity:.55}.alert-snooze{margin-left:6px;font-size:11px;padding:0 6px;cursor:pointer}'
    + '.alert-snooze-chip{margin-left:6px;font-size:11px;color:#a1aec4}'
    + '.session-mode{font-size:12px;font-weight:700;letter-spacing:.04em;padding:1px 8px;border-radius:10px;background:#3f3f46;color:#e4e4e7;white-space:nowrap}'
    + '.session-mode[data-mode="LIVE"]{background:#14532d;color:#bbf7d0}.session-mode[data-mode="PRE_OPEN"]{background:#1e3a5f;color:#bfdbfe}'
    + '.session-mode[data-mode="CLOSING"]{background:#713f12;color:#fde68a}.session-mode[data-mode="UNKNOWN"]{background:#7f1d1d;color:#fecaca}';
  document.head.appendChild(style);

  // ── state read from the server ───────────────────────────────────────────────────────────────────────────────────
  // T-389.1: polled through the shared desk poller (one timer, paused while the tab is hidden); refresh() loads at once.
  const DESK_POLL = window.MIA_DESK_POLL || null;
  const ACKS_URL = BASE + '/alerts/acks', MODE_URL = BASE + '/session/mode';
  let acks = new Map(), snoozeChoices = [5, 15], serverOk = false;
  function takeAcks(body) {
    try {
      if (!body) throw new Error('no body');
      acks = new Map((body.acks || []).map(a => [a.key, a]));
      if (Array.isArray(body.snooze_minutes) && body.snooze_minutes.length) snoozeChoices = body.snooze_minutes;
      serverOk = true;
    } catch { serverOk = false; }
    decorate();
    notify();
  }
  async function refresh() {
    if (DESK_POLL) return DESK_POLL.refreshNow(ACKS_URL);
    let body = null;
    try {
      const r = await fetch(ACKS_URL, {cache: 'no-store'});
      if (!r.ok) throw new Error(String(r.status));
      body = await r.json();
    } catch { body = null; }
    takeAcks(body);
  }

  // Tell ideas-view.js when the acknowledged / snoozed set changed (it repaints its badges and the tab title).
  let lastSig = '';
  function notify() {
    const sig = [...acks.values()].map(a => `${a.key}:${a.acked ? 1 : 0}:${a.snoozed && a.snooze_until && Date.parse(a.snooze_until) > Date.now() ? 1 : 0}`).sort().join(',');
    if (sig === lastSig) return;
    lastSig = sig;
    try { window.dispatchEvent(new CustomEvent('mia-alert-acks')); } catch { /* optional */ }
  }

  // ── a row's identity: the same text on the phone and the desktop; a repeat at a later time is a new key (re-arm) ──
  const text = (row, cls) => (row.querySelector('.' + cls)?.textContent || '').trim();
  function describe(row) {
    if (row.dataset && row.dataset.groupId) {   // the real group id and event type (ideas-view.js, T-283 hook #2)
      const tierG = row.dataset.tier || (/tier-(critical|action|info)/.exec(row.className) || [])[1] || '';
      return {key: row.dataset.groupId, tier: tierG, kind: row.dataset.eventType || '', symbol: text(row, 'alert-name'), grouped: true};
    }
    const tier = (/\btier-(critical|action|info)\b/.exec(row.className) || [])[1] || '';
    const kind = text(row, 'alert-type').toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_|_$/g, '');
    const symbol = text(row, 'alert-name');
    return {key: [istDay(), tier, text(row, 'alert-time'), kind, symbol].join('|'), tier, kind, symbol};
  }
  const rows = () => [...document.querySelectorAll('.alerts-feed .alert-row')];

  async function post(path, body) {
    try {
      const r = await fetch(BASE + path, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({...body, source: source()})});
      if (!r.ok) return null;
      return await r.json();
    } catch { return null; }
  }
  const sendAck = d => post('/alerts/ack', {key: d.key, symbol: d.symbol, kind: d.kind, tier: d.tier});
  const sendSnooze = (d, minutes) => post('/alerts/snooze', {key: d.key, symbol: d.symbol, kind: d.kind, tier: d.tier, minutes});

  // Event delegation on the document, capture phase: runs before the row's own handler (which stops propagation).
  document.addEventListener('click', event => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const ackBtn = target.closest('.alert-ack');
    if (ackBtn && !ackBtn.disabled) {
      const row = ackBtn.closest('.alert-row');
      if (row && !row.dataset.groupId) { /* rows with a group id are acknowledged by ideas-view.js through the hook */ const d = describe(row); acks.set(d.key, {...(acks.get(d.key) || {}), key: d.key, acked: true}); sendAck(d).then(refresh); }
      return;
    }
    const snoozeBtn = target.closest('.alert-snooze');
    if (snoozeBtn) {
      event.stopPropagation();
      const row = snoozeBtn.closest('.alert-row');
      if (row) { const d = describe(row); sendSnooze(d, Number(snoozeBtn.dataset.minutes)).then(refresh); }
      return;
    }
    if (target.closest('.alerts-tools button') && /acknowledge all/i.test(target.textContent || '')) {
      Promise.all(rows().filter(r => !r.classList.contains('is-acked') && !r.dataset.groupId).map(r => sendAck(describe(r)))).then(refresh);
    }
  }, true);

  function remaining(until) {
    const s = Math.max(0, Math.round((Date.parse(until) - Date.now()) / 1000));
    return s >= 60 ? Math.ceil(s / 60) + 'm' : s + 's';
  }
  function closeMenus(except) {
    document.querySelectorAll('.alert-snooze-menu:not([hidden])').forEach(m => {
      if (m === except) return;
      m.hidden = true; m.previousElementSibling?.setAttribute('aria-expanded', 'false');
    });
  }
  function snoozeCluster() {
    const wrap = el('span', 'alert-snooze-wrap');
    const btn = el('button', 'alert-icon alert-snooze-btn');
    {   // a small alarm-clock icon, built with DOM calls (no markup strings)
      const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg');
      for (const [k, v] of [['viewBox', '0 0 24 24'], ['width', '14'], ['height', '14'], ['fill', 'none'], ['stroke', 'currentColor'], ['stroke-width', '2'], ['stroke-linecap', 'round'], ['aria-hidden', 'true']]) svg.setAttribute(k, v);
      const c = document.createElementNS(NS, 'circle'); c.setAttribute('cx', '12'); c.setAttribute('cy', '13'); c.setAttribute('r', '8'); svg.appendChild(c);
      for (const d of ['M12 9v4l2.5 2', 'M5 3 2 6M19 3l3 3']) { const p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); svg.appendChild(p); }
      btn.appendChild(svg);
    }
    btn.type = 'button'; btn.title = 'Snooze: dim this alert for a few minutes (it stays in the feed)';
    btn.setAttribute('aria-label', 'Snooze this alert'); btn.setAttribute('aria-haspopup', 'menu'); btn.setAttribute('aria-expanded', 'false');
    const menu = el('span', 'alert-snooze-menu'); menu.setAttribute('role', 'menu'); menu.hidden = true;
    for (const m of snoozeChoices) {
      const b = el('button', 'alert-snooze', m + ' min');
      b.type = 'button'; b.dataset.minutes = String(m); b.setAttribute('role', 'menuitem'); b.title = 'Dim this alert for ' + m + ' minutes (it stays in the feed)';
      menu.appendChild(b);
    }
    btn.addEventListener('click', event => {
      event.stopPropagation();
      const open = menu.hidden;
      closeMenus(menu);
      menu.hidden = !open; btn.setAttribute('aria-expanded', String(open));
      if (open) menu.querySelector('button')?.focus({preventScroll: true});
    });
    menu.addEventListener('keydown', event => {
      const items = [...menu.querySelectorAll('button')], i = items.indexOf(document.activeElement);
      if (event.key === 'Escape') { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); btn.focus(); event.stopPropagation(); }
      else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') { items[(i + 1) % items.length]?.focus(); event.preventDefault(); }
      else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') { items[(i - 1 + items.length) % items.length]?.focus(); event.preventDefault(); }
    });
    wrap.append(btn, menu);
    return wrap;
  }
  document.addEventListener('click', event => { if (!(event.target instanceof Element) || !event.target.closest('.alert-snooze-wrap')) closeMenus(); });
  // Idempotent: only touches a row when its server state and decoration disagree.
  function decorate() {
    for (const row of rows()) {
      const d = describe(row), a = acks.get(d.key);
      const btn = row.querySelector('.alert-ack');
      if (a && a.acked) {
        row.classList.add('is-acked');
        if (btn && !btn.disabled) { btn.textContent = '✓'; btn.disabled = true; btn.title = 'Acknowledged'; btn.setAttribute('aria-label', 'Acknowledged'); }
      }
      const snoozed = !!(a && a.snoozed && a.snooze_until && d.tier !== 'critical' && Date.parse(a.snooze_until) > Date.now());
      row.classList.toggle('is-snoozed', snoozed);
      let chip = row.querySelector('.alert-snooze-chip');
      if (snoozed) {
        if (!chip) { chip = el('span', 'alert-snooze-chip'); row.appendChild(chip); }
        const label = 'snoozed ' + remaining(a.snooze_until);
        if (chip.textContent !== label) chip.textContent = label;
      } else if (chip) chip.remove();
      // Snooze is offered on ACTION alerts only; a CRITICAL alert can be acknowledged, never snoozed.
      // R-101 (user 6 Oct): one small snooze icon beside the ack icon opens an inline menu (5 / 15 min); keyboard: Enter /
      // Space opens, arrows move, Esc closes and returns focus. The 5 / 15 buttons keep the .alert-snooze class.
      if (d.tier === 'action' && serverOk && !snoozed) {
        if (!row.querySelector('.alert-snooze-wrap')) row.appendChild(snoozeCluster(row));
      } else row.querySelectorAll('.alert-snooze-wrap').forEach(b => b.remove());
    }
  }

  // ── session mode in the page header: from the server exchange calendar, never the browser clock ──────────────────
  const modeBadge = el('span', 'session-mode', 'Session …');
  modeBadge.id = 'session-mode'; modeBadge.setAttribute('role', 'status'); modeBadge.dataset.mode = 'UNKNOWN';
  (document.getElementById('session-slot') || document.querySelector('.topbar-right') || document.querySelector('.topbar'))?.prepend(modeBadge);   // R-101: header row 1
  const mins = s => (s >= 3600 ? Math.floor(s / 3600) + 'h ' + Math.round((s % 3600) / 60) + 'm' : Math.max(1, Math.round(s / 60)) + 'm');
  async function loadMode() {
    if (DESK_POLL) return DESK_POLL.refreshNow(MODE_URL);
    let b = null;
    try {
      const r = await fetch(MODE_URL, {cache: 'no-store'});
      if (!r.ok) throw new Error(String(r.status));
      b = await r.json();
    } catch { b = null; }
    paintMode(b);
  }
  function paintMode(b) {   // b = the /session/mode body, or null when it could not be read
    let label = 'Session unknown', mode = 'UNKNOWN', title = 'Session mode unavailable';
    try {
      if (!b) throw new Error('unavailable');
      mode = String(b.mode || 'UNKNOWN');
      label = {PRE_OPEN: 'PRE-OPEN', LIVE: 'IN SESSION', CLOSING: 'CLOSING', CLOSED: 'CLOSED', HOLIDAY: 'HOLIDAY'}[mode] || 'Session unknown';
      if (mode === 'PRE_OPEN' && b.opens_in_seconds != null) label += ' · opens in ' + mins(b.opens_in_seconds);
      if (mode === 'CLOSING' && b.closes_in_seconds != null) label += ' · closes in ' + mins(b.closes_in_seconds);
      title = 'Session mode from the exchange calendar (' + (b.session || '?') + ')' + (b.calendar_verified ? '' : ' - calendar not verified');
    } catch { /* unknown is shown as unknown */ }
    modeBadge.textContent = label; modeBadge.dataset.mode = mode; modeBadge.title = title;
    window.MIA_SESSION_MODE = mode;
  }

  const isSnoozedKey = key => { const a = acks.get(key); return !!(a && a.snoozed && a.snooze_until && Date.parse(a.snooze_until) > Date.now()); };
  // Hook API for ideas-view.js: group = {id, tier, latest}. A CRITICAL alert is never reported as snoozed.
  window.MIA_ALERT_ACKS = {
    describe, refresh,
    isAcked: key => !!acks.get(key)?.acked,
    isAckedGroup: g => !!(g && acks.get(String(g.id))?.acked),
    isSnoozed: key => isSnoozedKey(String(key)) && !(acks.get(String(key))?.tier === 'critical'),
    ack: (key, meta = {}) => {
      key = String(key);
      acks.set(key, {...(acks.get(key) || {}), key, acked: true});
      return post('/alerts/ack', {key, symbol: meta.symbol || '', kind: meta.kind || '', tier: meta.tier}).then(refresh);
    },
  };
  if (DESK_POLL) {
    DESK_POLL.subscribe(ACKS_URL, POLL_MS, takeAcks, () => takeAcks(null));
    DESK_POLL.subscribe(MODE_URL, MODE_MS, paintMode, () => paintMode(null));
  } else {
    refresh(); loadMode();
    setInterval(refresh, POLL_MS); setInterval(loadMode, MODE_MS);
  }
  setInterval(decorate, DECORATE_MS);   // DOM only, no request
})();

// ── R-101 alert history + the per-user daily alert cap (user 6 Oct) ─────────────────────────────────────────────────
// Kept in this file because the :3000 proxy already forwards it. Study and display state only: nothing here approves,
// sends, orders or hides an alert. The cap is stored server-side (GET/POST /api/orchestrator/ui-prefs/alert-cap) so the
// phone and the PC agree; nothing is kept in browser storage. CRITICAL stop / exit alerts are never capped (ideas-view.js).
// The history section ("Alert history (today: N)") sits at the bottom of the Triggered tab and is patched in place.
(() => {
  const BASE = '/api/orchestrator';
  const HISTORY_MS = 60000;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const source = () => (window.matchMedia && window.matchMedia('(max-width: 700px)').matches ? 'phone' : 'desktop');
  const istDay = () => { try { return new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}); } catch { return ''; } };
  const hm = iso => { try { return new Date(iso).toLocaleTimeString('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false}); } catch { return '—'; } };
  const words = s => String(s || '').toLowerCase().replaceAll('_', ' ');

  // ── the cap control on header row 2 ──
  window.MIA_ALERT_CAP = {value: null, ready: false};
  const capBox = el('label', 'alert-cap-ctl');
  capBox.title = 'Alerts per day: after this many ACTION alerts today the rest collapse into one line (still kept in the alert history). CRITICAL stop / exit alerts on taken trades are never capped. Saved for every device.';
  const capSel = el('select'); capSel.id = 'alert-cap'; capSel.setAttribute('aria-label', 'Alerts per day');
  capBox.append(el('span', 'alert-cap-label', 'Alerts/day'), capSel);
  (document.querySelector('.topbar-tools') || document.querySelector('.topbar-right') || document.body).appendChild(capBox);
  function paintCap(body) {
    const choices = Array.isArray(body?.choices) && body.choices.length ? body.choices : [5, 10, 20, 30, 50];
    const values = ['', ...choices.map(String)];
    if (body?.value != null && !values.includes(String(body.value))) values.push(String(body.value));
    if ([...capSel.options].map(o => o.value).join(',') !== values.join(',')) {
      capSel.replaceChildren(...values.map(v => { const o = el('option', null, v ? v : 'No cap'); o.value = v; return o; }));
    }
    capSel.value = body?.value == null ? '' : String(body.value);
    const prev = window.MIA_ALERT_CAP.value;
    window.MIA_ALERT_CAP = {value: body?.value ?? null, ready: true};
    if (prev !== window.MIA_ALERT_CAP.value) { try { window.dispatchEvent(new CustomEvent('mia-alert-cap')); } catch { /* optional */ } }
  }
  const DESK_POLL = window.MIA_DESK_POLL || null;   // T-389.1: one shared timer per source, paused while the tab is hidden
  const CAP_URL = BASE + '/ui-prefs/alert-cap', HISTORY_KEY = BASE + '/alerts/history';
  async function loadCap() {
    if (DESK_POLL) return DESK_POLL.refreshNow(CAP_URL);
    try { const r = await fetch(BASE + '/ui-prefs/alert-cap', {cache: 'no-store'}); if (r.ok) paintCap(await r.json()); } catch { /* no cap shown as no cap */ }
  }
  capSel.addEventListener('change', async () => {
    const value = capSel.value ? Number(capSel.value) : null;
    try {
      const r = await fetch(BASE + '/ui-prefs/alert-cap', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({value, source: source()})});
      if (r.ok) paintCap(await r.json()); else loadCap();
    } catch { loadCap(); }
  });

  // ── display facts for the history (first time only per alert and state) ──
  const sent = new Set();
  let queue = [], timer = null;
  function queueMarks(ids, state) { for (const id of ids || []) { const k = id + '|' + state; if (!sent.has(k)) { sent.add(k); queue.push({event_id: String(id), state}); } } }
  function flush() {
    timer = null;
    if (!queue.length) return;
    const items = queue.splice(0, 1000);
    fetch(BASE + '/alerts/history/marks', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({items, source: source()})})
      .then(r => { if (!r.ok) throw new Error(String(r.status)); }).catch(() => { items.forEach(i => sent.delete(i.event_id + '|' + i.state)); });
    if (queue.length) timer = setTimeout(flush, 500);
  }
  window.addEventListener('mia-alert-display', event => {
    const d = event.detail || {};
    queueMarks(d.shown, 'SHOWN'); queueMarks(d.collapsed, 'COLLAPSED'); queueMarks(d.capped, 'CAPPED');
    if (!timer) timer = setTimeout(flush, 1500);
  });

  // ── the history section ──
  const panel = el('details', 'mon-section ah-panel'); panel.id = 'alert-history';
  const head = el('summary', 'ah-summary', 'Alert history (today: …)');
  const tools = el('div', 'ah-tools');
  const csv = el('a', 'btn btn-small ah-csv', 'Download CSV'); csv.setAttribute('download', '');
  const note = el('span', 'ah-note', 'Every alert generated today, including collapsed, capped and snoozed ones: study data for refining the model.');
  tools.append(csv, note);
  const wrap = el('div', 'ah-wrap');
  const table = el('table', 'ah-table'), tbody = el('tbody');
  const thead = el('thead'), hr = el('tr');
  for (const h of ['Time', 'Tier', 'Type', 'Symbol', 'Shown as', 'Summary']) hr.appendChild(el('th', null, h));
  thead.appendChild(hr); table.append(thead, tbody); wrap.appendChild(table);
  const empty = el('p', 'ah-empty', 'No alerts recorded today yet.');
  panel.append(head, tools, empty, wrap);
  const app = document.getElementById('app');
  // bottom of the Triggered tab, just above the session outcomes (which stay last on the page, T-236)
  const outcomes = document.getElementById('outcomes-panel');
  if (outcomes && outcomes.parentNode) outcomes.parentNode.insertBefore(panel, outcomes); else if (app) app.appendChild(panel);
  window.addEventListener('workspace-visible', e => { panel.hidden = e.detail !== 'Triggered'; });
  const rowsById = new Map();
  function shownAs(r) {
    const s = [];
    if (r.shown) s.push('shown'); if (r.collapsed) s.push('collapsed'); if (r.capped) s.push('capped');
    if (r.acked) s.push('acked'); if (r.snoozed) s.push('snoozed');
    return s.join(' · ') || 'recorded';
  }
  function paint(body) {
    const items = body.items || [];
    const label = `Alert history (today: ${body.count ?? items.length})`;
    if (head.textContent !== label) head.textContent = label;
    head.title = `critical ${body.by_tier?.critical ?? 0} · action ${body.by_tier?.action ?? 0} · info ${body.by_tier?.info ?? 0}`;
    empty.hidden = items.length > 0; wrap.hidden = !items.length;
    const keep = new Set();
    let anchor = null;
    for (const r of items) {
      keep.add(r.event_id);
      let entry = rowsById.get(r.event_id);
      if (!entry) { entry = {tr: el('tr'), sig: ''}; rowsById.set(r.event_id, entry); }
      const tone = r.tier === 'info' ? 'info' : /TARGET/.test(r.event_type || '') ? 'target' : r.tier === 'critical' ? 'stop' : 'warn';
      const cells = [hm(r.event_at), r.tier, words(r.event_type), r.name || r.tradingsymbol || r.symbol || '—', shownAs(r), r.summary || ''];
      const sig = cells.join('|');
      if (entry.sig !== sig) {
        entry.sig = sig; entry.tr.dataset.tone = tone;
        entry.tr.replaceChildren(...cells.map((c, i) => el('td', i === 1 ? 'ah-tier' : null, String(c))));
      }
      const next = anchor ? anchor.nextSibling : tbody.firstChild;
      if (next !== entry.tr) tbody.insertBefore(entry.tr, next);
      anchor = entry.tr;
    }
    rowsById.forEach((entry, id) => { if (!keep.has(id)) { entry.tr.remove(); rowsById.delete(id); } });
  }
  // the query carries today's IST date, so the source is keyed without it and the loader builds the URL on every load
  async function fetchHistory() {
    const day = istDay();
    csv.href = BASE + '/alerts/history.csv?date=' + encodeURIComponent(day);
    const r = await fetch(BASE + '/alerts/history?date=' + encodeURIComponent(day), {cache: 'no-store'});
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }
  const historyFailed = () => { if (/…/.test(head.textContent)) head.textContent = 'Alert history (unavailable)'; };
  const takeHistory = body => { try { paint(body); } catch { historyFailed(); } };
  async function loadHistory() {
    if (DESK_POLL) return DESK_POLL.refreshNow(HISTORY_KEY);
    try { takeHistory(await fetchHistory()); } catch { historyFailed(); }
  }
  panel.addEventListener('toggle', () => { if (panel.open) loadHistory(); });
  window.MIA_ALERT_HISTORY = {reload: loadHistory};
  if (DESK_POLL) {
    DESK_POLL.subscribe(CAP_URL, HISTORY_MS, paintCap, () => { /* no cap shown as no cap */ });
    DESK_POLL.subscribe(HISTORY_KEY, HISTORY_MS, takeHistory, historyFailed, {load: fetchHistory});
  } else {
    loadCap(); loadHistory();
    setInterval(loadHistory, HISTORY_MS); setInterval(loadCap, HISTORY_MS);
  }
})();
