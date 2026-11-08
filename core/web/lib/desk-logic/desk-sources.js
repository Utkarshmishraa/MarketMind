"use strict";
// T-2524: the read table of the shared desk modules (one list, never a copy): each source's ideas path and poll period
// (ms). T-3266: the Desk itself is one prepared read (components/desk/DeskView.jsx, GET /api/ideas/desk/view); the old
// Desk's own sources (picks, observed signals, plan, session, budget, risk day, list config, test mode, session outcomes,
// alert history, day policy, NIFTY card, family evidence, Desk watch, acks, alert cap) are deleted with it. What is left
// is what the Charts Desk list reads (hooks/query-core DATASETS: the same URLs; tests/t1510 and t1752 keep them one).
// T-2795: `lane: 'later'` = a low-priority panel for the browser's one read order (lib/read-order.js); none now.
// Pure data, no imports.
(function () {
  const API_BASE = '/api/ideas';
  const SOURCES = Object.freeze({
    // T-602: view=desk leaves each entry card's evidence out (CASE_DETAIL_KEYS); the case file reads it from
    // GET /inbox/{event_id} when the card opens. alerts-fx.js polls this SAME url.
    monitor: {url: `${API_BASE}/monitor?mode=live&view=desk`, ms: 15000},
    ideas: {url: `${API_BASE}/list?mode=live&limit=400&session=latest&carry=true`, ms: 60000},
    history: {url: `${API_BASE}/inbox?mode=live&limit=200&view=history`, ms: 60000},
  });
  module.exports = Object.freeze({API_BASE, SOURCES});
})();
