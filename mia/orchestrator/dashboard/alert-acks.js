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
  let acks = new Map(), snoozeChoices = [5, 15], serverOk = false;
  async function refresh() {
    try {
      const r = await fetch(BASE + '/alerts/acks', {cache: 'no-store'});
      if (!r.ok) throw new Error(String(r.status));
      const body = await r.json();
      acks = new Map((body.acks || []).map(a => [a.key, a]));
      if (Array.isArray(body.snooze_minutes) && body.snooze_minutes.length) snoozeChoices = body.snooze_minutes;
      serverOk = true;
    } catch { serverOk = false; }
    decorate();
    notify();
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
  // Idempotent: only touches a row when its server state and decoration disagree.
  function decorate() {
    for (const row of rows()) {
      const d = describe(row), a = acks.get(d.key);
      const btn = row.querySelector('.alert-ack');
      if (a && a.acked) {
        row.classList.add('is-acked');
        if (btn && !btn.disabled) { btn.textContent = '✓'; btn.disabled = true; btn.title = 'Acknowledged'; }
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
      if (d.tier === 'action' && serverOk && !snoozed) {
        if (!row.querySelector('.alert-snooze')) {
          for (const m of snoozeChoices) {
            const b = el('button', 'alert-snooze', 'Snooze ' + m + 'm');
            b.type = 'button'; b.dataset.minutes = String(m); b.title = 'Dim this alert for ' + m + ' minutes (it stays in the feed)';
            row.appendChild(b);
          }
        }
      } else row.querySelectorAll('.alert-snooze').forEach(b => b.remove());
    }
  }

  // ── session mode in the page header: from the server exchange calendar, never the browser clock ──────────────────
  const modeBadge = el('span', 'session-mode', 'Session …');
  modeBadge.id = 'session-mode'; modeBadge.setAttribute('role', 'status'); modeBadge.dataset.mode = 'UNKNOWN';
  (document.querySelector('.topbar-right') || document.querySelector('.topbar'))?.prepend(modeBadge);
  const mins = s => (s >= 3600 ? Math.floor(s / 3600) + 'h ' + Math.round((s % 3600) / 60) + 'm' : Math.max(1, Math.round(s / 60)) + 'm');
  async function loadMode() {
    let label = 'Session unknown', mode = 'UNKNOWN', title = 'Session mode unavailable';
    try {
      const r = await fetch(BASE + '/session/mode', {cache: 'no-store'});
      if (!r.ok) throw new Error(String(r.status));
      const b = await r.json();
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
  refresh(); loadMode();
  setInterval(refresh, POLL_MS); setInterval(decorate, DECORATE_MS); setInterval(loadMode, MODE_MS);
})();
