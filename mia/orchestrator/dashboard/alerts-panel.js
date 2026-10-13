"use strict";
window.MIA_ALERTS_PANEL = Object.freeze({
  create(ctx) {
  // ── alerts feed (T-254 O-12, R-090): tiers from the server (config/alerts.yaml), alarm-management load control ───────
  // CRITICAL (stop / exit / daily limit on a position you hold): always its own row, sound allowed, never grouped or
  // collapsed. ACTION: visible, no sound, repeats grouped with a count, a quiet dot only. INFO: one summary line that
  // expands. Flood mode (rate above the configured threshold): CRITICAL stays, everything else is one expandable row per
  // type until the rate falls. Nothing is dropped. Rows keep their place: order comes from the group's first event.
  const alertRows = new Map();        // group id -> {node, sig, group}
  const alertSummaries = new Map();   // summary key -> {node, head, body, sig}
  let alertsLoaded = false, lastAlertList = [];
  const ACKS = (() => { try { return new Set(JSON.parse(localStorage.getItem('alert-acks') || '[]')); } catch { return new Set(); } })();
  const saveAcks = () => { try { localStorage.setItem('alert-acks', JSON.stringify([...ACKS].slice(-300))); } catch {} };
  // T-283 hooks #1-#3 (docs/designs/T-283-hooks.md): the server acknowledgement (alert-acks.js, loaded after this file, so
  // always called lazily) also counts, so another device's / a reloaded browser's ack clears badges and the tab title.
  // The server key is the group's first event id and its real event type, never the visible row text.
  const serverAcked = g => Boolean(window.MIA_ALERT_ACKS?.isAckedGroup?.(g));
  const isAcked = g => ACKS.has(g.id) || serverAcked(g);
  const isSnoozed = g => g.tier !== 'critical' && Boolean(window.MIA_ALERT_ACKS?.isSnoozed?.(g.id));   // CRITICAL is never snoozed
  const ackGroup = g => {
    ACKS.add(g.id);
    window.MIA_ALERT_ACKS?.ack?.(g.id, {symbol: alertName(g.latest), kind: g.latest.event_type, tier: g.tier});
  };
  window.addEventListener('mia-alert-acks', () => { if (alertsLoaded) renderAlerts(lastAlertList); });   // server state changed: repaint badges and rows in place
  const CRITICAL_RE = /(STOP_HIT|LOSS_EXIT|LIMIT_LOSS|EXIT|STOPPED)/;
  const ACTION_RE = /(TARGET|TRAIL|BOOK|DAILY|LIMIT|STOP_NEAR|STOP_ADVISED|EARLY_EXIT)/;
  // The server stamps `tier` on every alert. This fallback (an older server, or an invalid alerts.yaml) fails towards
  // visibility: critical / action apply to positions you HOLD only; anything else is info.
  function tierOf(a) {
    if (['critical', 'action', 'info'].includes(String(a.tier || '').toLowerCase())) return String(a.tier).toLowerCase();
    const type = String(a.event_type || '').toUpperCase();
    const held = Boolean(a.position_id) || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE';
    if (!held) return 'info';
    if (CRITICAL_RE.test(type) && !/EXPIRED/.test(type)) return 'critical';
    return ACTION_RE.test(type) ? 'action' : 'info';
  }
  const policy = () => (ctx.getMonitor()?.alerts_policy?.enabled ? ctx.getMonitor().alerts_policy : null);
  const alertStats = () => ctx.getMonitor()?.alert_stats || null;
  // Opening quiet window (server: risk.yaml opening_session_no_trade_minutes from market open): new idea alerts and
  // queue arrivals arrive silently. CRITICAL alerts for held positions never are.
  const inQuiet = () => {
    const p = policy(), now = Date.now();
    return Boolean(p?.quiet_from && p?.quiet_until && now >= Date.parse(p.quiet_from) && now < Date.parse(p.quiet_until));
  };
  const flooding = () => Boolean(policy() && alertStats()?.flood);
  function alertName(a) {
    if (a.name) return a.name;
    const byPos = a.position_id && ctx.activeRows.get(a.position_id)?.row?.name;
    if (byPos) return byPos;
    for (const entry of ctx.activeRows.values()) if (a.tradingsymbol && entry.row.tradingsymbol === a.tradingsymbol) return entry.row.name;
    for (const w of ctx.waitRows.values()) if (a.tradingsymbol && w.w.tradingsymbol === a.tradingsymbol) return w.w.idea?.name || a.tradingsymbol;
    return a.tradingsymbol || a.symbol || a.title || '';
  }
  function groupAlerts(list) {
    const win = (Number(policy()?.group_window_seconds) || Number(ctx.getMonitor()?.config?.dedupe_seconds) || 300) * 1000;
    const asc = list.slice().sort((a, b) => ctx.tsOf(a.event_at) - ctx.tsOf(b.event_at) || String(a.event_id).localeCompare(String(b.event_id)));
    const open = new Map(), out = [];
    for (const a of asc) {
      const tier = tierOf(a), key = `${a.position_id || a.tradingsymbol || a.symbol}|${a.event_type}`;
      const g = tier === 'critical' ? null : open.get(key);   // CRITICAL is never grouped: every stop / exit is its own row
      if (g && g.tier === tier && ctx.tsOf(a.event_at) - g.last <= win) { g.count += 1; g.last = ctx.tsOf(a.event_at); g.latest = a; g.ids.push(a.event_id); continue; }
      const fresh = {id: a.event_id, tier, first: ctx.tsOf(a.event_at), last: ctx.tsOf(a.event_at), count: 1, latest: a, ids: [a.event_id]};
      if (tier !== 'critical') open.set(key, fresh);
      out.push(fresh);
    }
    return out.sort((a, b) => b.first - a.first || String(b.id).localeCompare(String(a.id)));
  }
  // At most one sound per sound_min_gap_seconds across the page (shared with trade-alarm.js), CRITICAL only.
  const soundGate = () => (window.MIA_SOUND_GATE = window.MIA_SOUND_GATE || {last: 0, gap: null});
  function soundAllowed() {
    const gate = soundGate(), now = Date.now();
    if (gate.gap != null && now - gate.last < gate.gap) return false;
    gate.last = now;
    return true;
  }
  let audioCtx = null;
  function beep() {
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      [880, 660].forEach((freq, i) => {
        const osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
        osc.frequency.value = freq; gain.gain.value = 0.08;
        osc.connect(gain); gain.connect(audioCtx.destination);
        osc.start(audioCtx.currentTime + i * 0.22); osc.stop(audioCtx.currentTime + i * 0.22 + 0.18);
      });
    } catch { /* audio blocked: the visual tier colour still shows */ }
  }
  ctx.soundBox.addEventListener('change', () => { ctx.setPref('alert-sound', ctx.soundBox.checked); if (ctx.soundBox.checked) beep(); });
  const baseTitle = document.title;
  function updateAlertBadges(groups) {
    const critical = groups.filter(g => g.tier === 'critical' && !isAcked(g)).length;
    const action = groups.filter(g => g.tier === 'action' && !isAcked(g) && !isSnoozed(g)).length;   // a snoozed ACTION stays quiet until the snooze ends
    // tab title: CRITICAL count only; ACTION is a quiet dot; INFO never
    document.title = critical ? `(${critical}) ${baseTitle}` : action ? `● ${baseTitle}` : baseTitle;
    return {critical, action};
  }
  function renderMeter() {
    const s = alertStats(), p = policy();
    ctx.alertsMeter.hidden = !(s && p);
    ctx.alertsFlood.hidden = !flooding();
    if (!s || !p) return;
    const bt = s.by_tier || {};
    ctx.alertsMeter.dataset.level = s.level;
    ctx.alertsMeter.replaceChildren(ctx.el('span', 'meter-dot'),
      document.createTextNode(`Alert load ${s.level.toUpperCase()} · ${s.current_window} in ${s.window_minutes} min (peak ${s.peak_window}) · today ${bt.critical || 0} critical, ${bt.action || 0} action, ${bt.info || 0} info`));
    ctx.alertsMeter.title = `Operator load: alerts of the counted tiers (${(s.count_tiers || []).join(' + ')}) in the last ${s.window_minutes} minutes. Green up to ${s.green_max}, amber up to ${s.amber_max}, red above (flood mode above ${s.flood_threshold}). Thresholds: config/alerts.yaml.`;
    ctx.setText(ctx.alertsFlood, `Flood mode: more than ${s.flood_threshold} alerts in ${s.window_minutes} minutes. CRITICAL alerts stay as they are; everything else is grouped by type below until the rate falls. Nothing is dropped; expand a row to read it.`);
  }
  function summaryEntry(key) {
    let entry = alertSummaries.get(key);
    if (!entry) {
      const node = ctx.el('details', 'alert-summary'), head = ctx.el('summary'), body = ctx.el('div', 'alert-summary-body');
      node.append(head, body);
      entry = {node, head, body, sig: null};
      alertSummaries.set(key, entry);
    }
    return entry;
  }
  // Put `nodes` into `parent` in order without touching nodes that are already in place.
  function placeNodes(parent, nodes, skip) {
    let anchor = null;
    for (const node of nodes) {
      let next = anchor ? anchor.nextSibling : parent.firstChild;
      if (next && next === skip) next = next.nextSibling;
      if (next !== node) parent.insertBefore(node, next);
      anchor = node;
    }
  }
  function paintRow(entry, g, tier) {
    const a = g.latest, acked = isAcked(g);
    const sig = JSON.stringify([g.count, g.last, tier, acked, alertName(a)]);
    if (entry.sig === sig) return;
    entry.sig = sig;
    const node = entry.node;
    node.className = `alert-row tier-${tier}${acked ? ' is-acked' : ''}${a.position_id ? ' is-link' : ''}`;
    node.dataset.tone = toneOf(a, tier);   // R-101 colour code: red = alert / stop, yellow = warning, green = target hit
    const kind = a.category === 'PERSONAL_TRADE' ? 'yours' : a.category === 'TRADE' ? 'trade' : ctx.words(a.category).toLowerCase();
    const win = Math.round((Number(policy()?.group_window_seconds) || Number(ctx.getMonitor()?.config?.dedupe_seconds) || 300) / 60);
    const count = g.count > 1 ? Object.assign(ctx.el('span', 'alert-count', `×${g.count}`), {title: `${g.count} repeats within ${win} min`}) : null;
    // R-101 (user 6 Oct): a small icon button instead of a big "Ack" button; the snooze icon is added by alert-acks.js
    const ack = ctx.el('button', `alert-ack alert-icon${acked ? ' is-done' : ''}`, '✓');
    ack.type = 'button';
    ack.title = acked ? 'Acknowledged' : 'Acknowledge: stops the highlight (the row stays in the feed)';
    ack.setAttribute('aria-label', acked ? 'Acknowledged' : 'Acknowledge this alert');
    ack.disabled = acked;
    ack.addEventListener('click', event => { event.stopPropagation(); ackGroup(g); saveAcks(); renderAlerts(lastAlertList); });
    node.dataset.groupId = String(g.id); node.dataset.eventType = String(a.event_type || ''); node.dataset.tier = tier;   // the server key: alert-acks.js decorates by it
    node.replaceChildren(ctx.el('span', 'alert-time', ctx.stamp(a.event_at)), ctx.el('span', 'alert-tier', tier === 'critical' ? 'CRITICAL' : tier === 'action' ? 'ACTION' : 'info'),
      ctx.el('span', 'alert-type', ctx.words(a.event_type || '')), ctx.el('span', 'alert-name', alertName(a)), ...(count ? [count] : []), ctx.el('span', 'mon-chip', kind), ack);
    node.title = `${a.title || ''}${a.event_at ? ` · ${ctx.ist(a.event_at)} IST` : ''}${a.tradingsymbol ? ` · ${a.tradingsymbol}` : ''} · alert only, nothing to approve`;
    node.onclick = a.position_id ? () => {
      ctx.selectKey(`pos:${a.position_id}`);
      ctx.activeRows.get(a.position_id)?.tr.scrollIntoView({block: 'nearest'});
    } : null;
  }
  // R-101 colour code for every alert class: stop / exit / loss / daily limit (and every CRITICAL) = red, any target = green,
  // the remaining ACTION alerts (stop near, trail / stop moved, early-exit warning, limit advice) = yellow, INFO = neutral.
  function toneOf(a, tier) {
    const t = String(a.event_type || '').toUpperCase();
    if (tier === 'info') return 'info';
    if (/TARGET/.test(t)) return 'target';
    if (tier === 'critical' || /(STOP_HIT|LOSS_EXIT|LIMIT_LOSS|DAILY_LIMIT|STOPPED)/.test(t)) return 'stop';
    return 'warn';
  }
  // R-101 per-user daily cap (header "Alerts/day", stored server-side by alert-acks.js): today's ACTION rows past the cap
  // collapse into one "N more alerts today (cap reached)" line. CRITICAL is never capped; info is already one summary line.
  const alertCap = () => { const v = window.MIA_ALERT_CAP?.value; return Number.isInteger(v) && v > 0 ? v : null; };
  // 2026-10-07 desk review item 1: the cap never hides an alert about the user's OWN open / taken trade (target hit, trail,
  // early-exit warning, stop): only new-idea style rows (no position, not a personal / tracked trade) count or collapse.
  function capEligible(g) { const a = (g && g.latest) || {}; return !(a.position_id || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE'); }
  window.addEventListener('mia-alert-cap', () => { if (alertsLoaded) renderAlerts(lastAlertList); });
  // 8 Oct 2026: the day policy (new-idea sound notes on queue rows, NSE calendar for carried ideas) arrived or changed
  window.addEventListener('mia-day-policy', () => { try { ctx.renderIdeas(false); if (ctx.getMonitor()) ctx.renderQueue(true); } catch { /* repainted on the next poll */ } });
  function renderAlerts(list) {
    lastAlertList = list;
    const groups = groupAlerts(list);
    const wanted = new Set(groups.map(g => g.id));
    alertRows.forEach((entry, id) => { if (!wanted.has(id)) { entry.node.remove(); alertRows.delete(id); } });
    const before = ctx.alertsFeed.scrollHeight, top = ctx.alertsFeed.scrollTop;
    const flood = flooding(), quiet = inQuiet();
    let newCritical = false;
    const info = [], byType = new Map(), top_ = [], capped = [];   // top_: {at, node}
    const cap = alertCap(), today = ctx.todayIst();
    const isToday = g => { try { return new Date(g.first).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}) === today; } catch { return true; } };
    const capSlots = new Set(groups.filter(g => g.tier === 'action' && isToday(g) && capEligible(g)).sort((x, y) => x.first - y.first).slice(0, cap ?? Infinity).map(g => g.id));
    for (const g of groups) {
      let entry = alertRows.get(g.id);
      if (!entry) {
        entry = {node: ctx.el('div', 'alert-row'), sig: null, group: g};
        alertRows.set(g.id, entry);
        if (alertsLoaded && g.tier === 'critical' && !isAcked(g)) newCritical = true;   // no flashing: sound / title only
      }
      entry.group = g;
      paintRow(entry, g, g.tier);
      if (g.tier === 'info') info.push({g, node: entry.node});
      else if (g.tier === 'action' && flood) {
        const type = String(g.latest.event_type || '');
        if (!byType.has(type)) byType.set(type, []);
        byType.get(type).push({g, node: entry.node});
      } else if (g.tier === 'action' && cap != null && isToday(g) && capEligible(g) && !capSlots.has(g.id)) capped.push({g, node: entry.node});
      else top_.push({at: g.first, node: entry.node});
    }
    const used = new Set();
    const summarise = (key, label, title, members) => {
      used.add(key);
      const s = summaryEntry(key);
      const sig = `${label}|${members.map(m => m.g.id).join(',')}`;
      if (s.sig !== sig) { s.sig = sig; s.head.textContent = label; s.node.className = `alert-summary tier-${members[0].g.tier}`; s.node.title = title; }
      placeNodes(s.body, members.map(m => m.node));
      return s.node;
    };
    const events = members => members.reduce((n, m) => n + m.g.count, 0);
    if (info.length) {
      const node = summarise('info', `${events(info)} info event${events(info) === 1 ? '' : 's'}`,
        'Your own opened / closed notices, engine and scanner notices and idea lifecycle notes: no badge, no sound. Click to read them.', info);
      top_.unshift({at: Infinity, node});
    }
    byType.forEach((members, type) => {
      const node = summarise(`flood:${type}`, `ACTION · ${ctx.words(type)} ×${events(members)}`, 'Flood mode: grouped by type; expand to read every alert (nothing is dropped).', members);
      top_.push({at: Math.max(...members.map(m => m.g.first)), node});
    });
    if (capped.length) {
      const n = events(capped);
      const node = summarise('cap', `${n} more alert${n === 1 ? '' : 's'} today (cap reached)`,
        `Your daily cap of ${cap} alerts is reached: further new-idea alerts are collapsed here (expand to read them) and kept in the alert history. Alerts about your own open / taken trades (targets, trails, early-exit warnings, stops) are never capped.`, capped);
      node.classList.add('alert-cap-line');
      top_.push({at: -Infinity, node});
    }
    alertSummaries.forEach((s, key) => { if (!used.has(key)) { s.node.remove(); alertSummaries.delete(key); } });
    // R-101: tell the alert history which alerts were shown, collapsed (info / flood) or capped (alert-acks.js records it)
    try {
      const ids = arr => arr.flatMap(m => m.g.ids);
      const shown = groups.filter(g => g.tier === 'critical' || (g.tier === 'action' && !flood && !capped.some(c => c.g === g))).flatMap(g => g.ids);
      window.dispatchEvent(new CustomEvent('mia-alert-display', {detail: {shown, collapsed: [...ids(info), ...[...byType.values()].flatMap(ids)], capped: ids(capped)}}));
    } catch { /* history is a study aid; the feed itself never depends on it */ }
    top_.sort((a, b) => b.at - a.at);
    placeNodes(ctx.alertsFeed, top_.map(t => t.node), ctx.alertsEmpty);
    const keep = new Set(top_.map(t => t.node));
    [...ctx.alertsFeed.children].forEach(child => { if (child !== ctx.alertsEmpty && !keep.has(child)) child.remove(); });
    if (top > 0) ctx.alertsFeed.scrollTop = top + (ctx.alertsFeed.scrollHeight - before);   // the user's place stays put
    ctx.alertsEmpty.hidden = groups.length > 0;
    if (!groups.length && ctx.alertsEmpty.parentNode !== ctx.alertsFeed) ctx.alertsFeed.appendChild(ctx.alertsEmpty);
    alertsLoaded = true;
    const {critical, action} = updateAlertBadges(groups);
    ctx.alertsSummary.classList.toggle('has-critical', critical > 0);
    renderMeter();
    ctx.setText(ctx.alertsSummary, `Alerts · ${top_.length}${critical ? ` · ${critical} critical unacknowledged` : ''}${!critical && action ? ' ●' : ''}${quiet ? ' · opening window: quiet' : ''}`,
      'Stop / target / trail / limit events of your positions. Alerts are never approvals.');
    if (newCritical && ctx.soundBox.checked && soundAllowed()) beep();
  }
  ctx.ackAll.addEventListener('click', () => {
    groupAlerts(lastAlertList).forEach(g => { if (!isAcked(g)) ackGroup(g); });
    saveAcks();
    renderAlerts(lastAlertList);
  });

  // T-333 (R-098): INFO line "N new observed signals" (counts from GET /api/orchestrator/observed-signals, handed over by
  // observed-panel.js in the `mia-observed-counts` event so the endpoint is read once). Collapsed, no sound, no badge, no
  // title change, and no Approve: an observed signal is never approvable. "New" = more than this browser tab has looked at today.
  const obsLine = ctx.el('details', 'alert-summary tier-info observed-line');
  obsLine.hidden = true;
  const obsHead = ctx.el('summary'), obsBody = ctx.el('div', 'alert-summary-body');
  const obsOpen = ctx.el('button', 'btn btn-small', 'Open the Observed signals panel');
  obsOpen.type = 'button';
  obsBody.append(ctx.el('p', 'mon-note', 'Observation only: these signals are tracked, never approvable, and make no sound. Nothing is ordered.'), obsOpen);
  obsLine.append(obsHead, obsBody);
  ctx.alertsSec.insertBefore(obsLine, ctx.alertsFeed);
  let obsTotal = 0;
  const obsKey = () => `observed-seen-${ctx.todayIst()}`;
  const obsSeen = () => { try { return Number(sessionStorage.getItem(obsKey())) || 0; } catch { return 0; } };
  function renderObserved(total) {
    obsTotal = ctx.num(total) ? total : 0;
    const fresh = Math.max(0, obsTotal - obsSeen());
    if (obsLine.hidden !== !fresh && ctx.hovering(ctx.alertsSec)) return;   // hover-freeze: the line appears / leaves on the next update
    obsLine.hidden = !fresh;
    ctx.setText(obsHead, `${fresh} new observed signal${fresh === 1 ? '' : 's'}`, 'Observed signals are shown for observation only (not approvable). Open to mark them as seen.');
  }
  obsLine.addEventListener('toggle', () => { if (obsLine.open) { try { sessionStorage.setItem(obsKey(), String(obsTotal)); } catch {} } });
  obsOpen.addEventListener('click', () => {
    const panel = document.getElementById('observed-panel');
    if (panel) { panel.hidden = false; panel.open = true; panel.scrollIntoView({block: 'nearest'}); }
    try { sessionStorage.setItem(obsKey(), String(obsTotal)); } catch {}
    renderObserved(obsTotal);
  });
  window.addEventListener('mia-observed-counts', event => renderObserved(event.detail?.total));

    return {policy, soundGate, renderAlerts, renderObserved, capEligible};
  }
});
