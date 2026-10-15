"use strict";
// Engine strip (R-084 / T-245): one line about the Market Minds signal engine plus a "Signals today" popover.
// Polls only the Orchestrator (/api/orchestrator/signal-engine), never the engine port. Server text is written with
// textContent only. Decision support: nothing here places orders or sends notifications.
(() => {
  const POLL_MS = 30000;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const clock = (iso) => { try { return new Date(iso).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false }); } catch { return ''; } };
  const num = (v) => (typeof v === 'number' && Number.isFinite(v)) ? v.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—';

  const style = document.createElement('style');
  style.textContent = `
    .engine-strip{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;padding:4px 12px;font-size:12px;
      background:#0d0d16;border-bottom:1px solid #1c1c2e;color:#a1aec4;position:relative}
    .engine-strip .es-badge{font-weight:700;padding:1px 8px;border-radius:10px;letter-spacing:.04em;cursor:help}
    .engine-strip .es-READY{background:#14532d;color:#bbf7d0}
    .engine-strip .es-DEGRADED{background:#713f12;color:#fde68a}
    .engine-strip .es-DISABLED{background:#3f3f46;color:#e4e4e7}
    .engine-strip .es-tag{color:#fbbf24;font-weight:600}
    .engine-strip button{background:#1c1c2e;color:#e8e8f4;border:1px solid #2a2a44;border-radius:6px;padding:1px 8px;cursor:pointer;font-size:12px}
    .engine-pop{position:absolute;top:100%;left:8px;right:8px;max-width:920px;z-index:40;background:#10101a;border:1px solid #2a2a44;
      border-radius:8px;padding:10px 12px;max-height:60vh;overflow:auto;box-shadow:0 8px 24px rgba(0,0,0,.5)}
    .engine-pop h4{margin:0 0 6px;font-size:13px;color:#e8e8f4}
    .engine-pop .es-note{color:#fbbf24;margin:0 0 8px}
    .engine-pop details{border-top:1px solid #1c1c2e;padding:5px 0}
    .engine-pop summary{cursor:pointer;color:#e8e8f4}
    .engine-pop ul{margin:4px 0 0 16px;padding:0;color:#c8d2e3}
    .engine-pop .es-ok{color:#4ade80}.engine-pop .es-no{color:#f87171}.engine-pop .es-unk{color:#fbbf24}`;
  document.head.appendChild(style);

  const strip = el('div', 'engine-strip');
  strip.setAttribute('role', 'status');
  const badge = el('span', 'es-badge es-DISABLED', 'ENGINE …');
  const detail = el('span', 'es-detail', '');
  const counts = el('span', 'es-counts', '');
  const tag = el('span', 'es-tag', '');
  const button = el('button', '', 'Signals today');
  button.type = 'button';
  button.setAttribute('aria-expanded', 'false');
  strip.append(el('strong', '', 'Signal engine'), badge, detail, counts, tag, button);
  const pop = el('div', 'engine-pop');
  pop.hidden = true;
  strip.appendChild(pop);

  function mount() {
    const bar = document.querySelector('header.topbar') || document.querySelector('header');
    if (bar && bar.parentNode) bar.parentNode.insertBefore(strip, bar.nextSibling);
    else (document.getElementById('app') || document.body).prepend(strip);
  }

  function condLine(c) {
    const li = el('li');
    const mark = c.ok === true ? ['✓ ', 'es-ok'] : c.ok === false ? ['✗ ', 'es-no'] : ['? ', 'es-unk'];
    li.append(el('span', mark[1], mark[0]), document.createTextNode(c.label || c.id || ''));
    if (c.value !== null && c.value !== undefined) li.append(document.createTextNode(` (value ${num(c.value)}, threshold ${num(c.threshold)})`));
    return li;
  }

  function renderPop(listing, health = {}) {
    pop.replaceChildren();
    pop.append(el('h4', '', 'Signals today'));
    if (health.market_data_state) {
      const feed = el('details');
      feed.append(el('summary', '', `Market data: ${String(health.market_data_state).replaceAll('_', ' ')}`));
      const facts = el('ul');
      for (const [symbol, row] of Object.entries(health.instruments || {})) {
        if (row.state === 'LIVE') continue;
        const quoteAt = row.last_exchange_at ? new Date(row.last_exchange_at).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : 'unknown';
        facts.append(el('li', '', `${symbol}: ${row.state || 'UNKNOWN'} · last quote ${quoteAt} IST · received ${num(row.receive_age_s)} s ago`));
      }
      if (!facts.children.length) facts.append(el('li', '', health.reason || 'No affected instrument reported'));
      feed.append(facts);
      pop.append(feed);
    }
    const observe = listing.mode !== 'submit';
    pop.append(el('p', 'es-note', observe
      ? 'UNPROVEN · observe-only: recorded and shown here, no inbox item is created.'
      : 'UNPROVEN · UNCALIBRATED rules, not validated on this system. Each submitted signal needs your approval in the inbox.'));
    const rows = listing.signals || [];
    if (!rows.length) pop.append(el('p', '', 'No signals yet today. No alert is better than a false alarm.'));
    for (const r of rows) {
      const d = el('details');
      const head = `${clock(r.bar_open)} · ${r.symbol} ${r.side} · ${String(r.status).toUpperCase()} · trigger ${num(r.trigger_close)} · invalidation ${num(r.invalidation)}`;
      d.append(el('summary', '', head));
      if (r.reason) d.append(el('div', '', r.reason));
      if (r.would_be) d.append(el('div', '', `If submit were on: ${r.would_be.status}${r.would_be.reason ? ' — ' + r.would_be.reason : ''}`));
      const ul = el('ul');
      for (const c of (r.conditions || [])) ul.append(condLine(c));
      d.append(ul);
      d.append(el('div', '', `config ${r.config_hash || '—'} · signal ${r.signal_id}`));
      pop.append(d);
    }
  }

  function render(data) {
    const h = data.health || {};
    const status = ['READY', 'DEGRADED', 'DISABLED'].includes(h.status) ? h.status : 'DISABLED';
    badge.className = `es-badge es-${status}`;
    badge.textContent = status;
    badge.title = `Service ${status}; market data ${h.market_data_state || 'unverified'}. ${h.reason || ''}`;
    const age = typeof h.last_tick_age_s === 'number' ? `${h.last_tick_age_s.toFixed(1)}s` : '—';
    const sym = h.symbols || {};
    const sig = h.signals_today || {};
    detail.textContent = `last tick ${age} · symbols ${sym.ticking ?? 0}/${sym.subscribed ?? 0}`
      + (h.market_data_state ? ` · feed ${String(h.market_data_state).replaceAll('_', ' ')}` : '')
      + (status !== 'READY' && h.reason ? ` · ${h.reason}` : '');
    const observe = (h.mode || (data.signals || {}).mode) !== 'submit';
    counts.textContent = `signals ${sig.observed ?? 0} observed · ${sig.submitted ?? 0} submitted · mode ${observe ? 'OBSERVE' : 'SUBMIT'}`;
    tag.textContent = observe ? 'UNPROVEN · observe-only' : 'UNPROVEN · UNCALIBRATED';
    tag.title = 'Rules are UNCALIBRATED and not validated on this system.';
    renderPop(data.signals || {}, h);
  }

  // T-389.1: polled through the shared desk poller (one timer, paused while the tab is hidden); poll() loads at once.
  const URL_ENGINE = '/api/orchestrator/signal-engine';
  const DESK_POLL = window.MIA_DESK_POLL || null;
  const unreachable = () => render({ health: { status: 'DISABLED', reason: 'ORCHESTRATOR_UNREACHABLE' }, signals: {} });
  const take = (data) => { try { render(data); } catch { unreachable(); } };
  async function poll() {
    if (DESK_POLL) return DESK_POLL.refreshNow(URL_ENGINE);
    try {
      const response = await fetch(URL_ENGINE, { cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      render(await response.json());
    } catch (error) {
      unreachable();
    }
  }

  button.addEventListener('click', () => {
    pop.hidden = !pop.hidden;
    button.setAttribute('aria-expanded', String(!pop.hidden));
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { pop.hidden = true; button.setAttribute('aria-expanded', 'false'); } });

  mount();
  // T-585: with desk v2 on this strip sits in the hidden old layout; Review > Engine reads /signal-engine itself while open
  if (window.MIA_DESK_V2_ON) { /* no poll */ }
  else if (DESK_POLL) DESK_POLL.subscribe(URL_ENGINE, POLL_MS, take, unreachable);
  else { poll(); setInterval(poll, POLL_MS); }
  window.MIA_ENGINE_STRIP = { render, poll };
})();
