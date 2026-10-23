// Live position prices on the desk (user, 8 Oct 2026: "position prices were not updating properly and lagging a lot").
// Reads GET /api/orchestrator/personal/prices (Tracker: the Kite stream tick, or the REST snapshot labelled delayed)
// every 1 s while a position is open and the tab is visible (MIA_DESK_POLL pauses hidden tabs), every 15 s otherwise.
//   window.MIA_LIVE_PRICES.overlay(row, nowMs) -> the monitor row with the live LTP, P&L and an age that counts up
//   'mia-live-prices' window event on every new price body (desk-v2 re-renders)
//   a new alert_seq (the Tracker raised an alert on a tick) refreshes the desk's monitor/alerts at once instead of
//   waiting up to 15 s for its next poll.
// Display only: nothing here decides, sizes or places anything.
(function (root) {
  'use strict';
  const URL_PRICES = '/api/orchestrator/personal/prices', MONITOR_URL = '/api/orchestrator/monitor?mode=live&view=desk';   // T-602: the desk's own /monitor url (one shared request)
  const OPEN_MS = 1000, IDLE_MS = 15000;
  const num = v => typeof v === 'number' && Number.isFinite(v);

  function create(env) {
    const poll = env.poll, target = env.target, clock = env.now || (() => Date.now());
    let body = null, receivedAt = 0, seq = null, stop = null, period = null;
    const byId = new Map(), byToken = new Map();

    function apply(data) {
      body = data && Array.isArray(data.items) ? data : {items: []};
      receivedAt = clock();
      byId.clear(); byToken.clear();
      for (const p of body.items) {
        if (p && p.id != null) byId.set(String(p.id), p);
        if (p && p.instrument_token != null) byToken.set(String(p.instrument_token), p);
      }
      if (seq !== null && num(body.alert_seq) && body.alert_seq > seq && poll.refreshNow) poll.refreshNow(MONITOR_URL);
      if (num(body.alert_seq)) seq = body.alert_seq;
      arm(body.items.length ? OPEN_MS : IDLE_MS);
      if (target && target.dispatchEvent && typeof target.CustomEvent === 'function') {
        target.dispatchEvent(new target.CustomEvent('mia-live-prices', {detail: {items: body.items.length}}));
      }
    }
    function arm(ms) {
      if (period === ms) return;
      period = ms;
      if (stop) stop();
      stop = poll.subscribe(URL_PRICES, ms, apply, () => { /* Tracker unreachable: the monitor's own prices stay */ });
    }
    function lookup(row) {
      if (!row) return null;
      return byId.get(String(row.position_id || row.key || '')) || (row.instrument_token != null ? byToken.get(String(row.instrument_token)) : null) || null;
    }
    function overlay(row, nowMs) {
      const p = lookup(row);
      if (!p || !num(p.ltp)) return row;
      const elapsed = Math.max(0, ((num(nowMs) ? nowMs : clock()) - receivedAt) / 1000);
      const age = num(p.age_seconds) ? Math.round((p.age_seconds + elapsed) * 10) / 10 : null;
      const max = body && body.quote && num(body.quote.max_age_seconds) ? body.quote.max_age_seconds : null;
      // T-1327: the stream's last trade (KITE_WS_TICK_LAST: no trade since) is its own state, keyed on the source only: never
      // "delayed (Kite snapshot)" and never stale / alerts paused by its age (the server checks treat it the same way)
      const lastTrade = p.source === 'KITE_WS_TICK_LAST';
      const out = {...row, ltp: p.ltp, quote_age_seconds: age, price_source: p.source, price_delayed: Boolean(p.delayed) && !lastTrade,
        price_live: !p.delayed && !lastTrade, price_label: p.price_label || null};   // the Tracker's own words for the price
      if (num(p.pnl)) out.pnl = p.pnl;
      if (lastTrade) out.quote_stale = false;
      else if (num(age) && num(max) && row.quote_state !== 'MARKET_CLOSED') out.quote_stale = age > max;
      return out;
    }
    arm(IDLE_MS);
    return {overlay, lookup, apply, get body() { return body; }, get periodMs() { return period; }};
  }

  if (typeof module === 'object' && module.exports) { module.exports = {create, URL_PRICES, MONITOR_URL}; return; }
  if (!root.MIA_DESK_POLL) return;
  root.MIA_LIVE_PRICES = create({poll: root.MIA_DESK_POLL, target: root});
})(typeof window !== 'undefined' ? window : globalThis);
