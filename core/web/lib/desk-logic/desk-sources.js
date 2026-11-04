"use strict";
// T-2524: the Desk's read table, moved out of desk-model.js (one list, never a copy): each source's Orchestrator path and
// poll period (ms). It is its own small file so the Desk page starts its reads (components/desk/desk-reads.js) while the
// Desk's code (desk-model.js and the rest, ~216 KB gzip) is still downloading. core/ideas/startup_warm.py DESK_READS
// warms these paths (core/ideas/tests/test_t2198_startup_warm.py keeps the two agreed). Pure data, no imports.
// T-2795: `lane: 'later'` = a low-priority panel: the browser's one read order (lib/read-order.js) sends it after the
// page's first reads have settled (3 s at the latest), never fewer times and never dropped.
(function () {
  const API_BASE = '/api/ideas';
  const SOURCES = Object.freeze({
    // T-602: view=desk leaves each entry card's evidence out (CASE_DETAIL_KEYS); the case file reads it from
    // GET /inbox/{event_id} when the card opens. alerts-fx.js polls this SAME url.
    monitor: {url: `${API_BASE}/monitor?mode=live&view=desk`, ms: 15000},
    picks: {url: `${API_BASE}/picks`, ms: 10000}, observed: {url: `${API_BASE}/observed-signals`, ms: 10000},
    // the Against the plan line (against-plan.js, T-2507) is the Desk's only use of this read: no plan row or strip (T-2486)
    plan: {url: `${API_BASE}/premarket-plan`, ms: 60000}, session: {url: `${API_BASE}/session/mode`, ms: 30000},
    budget: {url: `${API_BASE}/risk-budget`, ms: 60000}, riskDay: {url: `${API_BASE}/risk-day`, ms: 30000},
    ideas: {url: `${API_BASE}/list?mode=live&limit=400&notified_only=true&session=latest&carry=true`, ms: 60000}, config: {url: `${API_BASE}/list/config`, ms: 300000},
    history: {url: `${API_BASE}/inbox?mode=live&limit=200&view=history`, ms: 60000}, testMode: {url: `${API_BASE}/test-mode`, ms: 60000},
    outcomes: {url: `${API_BASE}/session-outcomes`, ms: 60000, lane: 'later'},
    // the SAME source key alert-acks.js polls (60 s); its loader adds today's IST date (?date=)
    alertHistory: {url: `${API_BASE}/alerts/history`, ms: 60000, lane: 'later'},
    // 8 Oct 2026: the SAME source key alerts-fx.js polls (new-idea sound policy, ranked shortlist, NSE calendar for carried ideas)
    dayPolicy: {url: `${API_BASE}/desk/day-policy`, ms: 300000},
    // T-409 / U1: the NIFTY market-context card (read-only)
    niftyCtx: {url: `${API_BASE}/nifty-context`, ms: 30000, lane: 'later'},
    // T-870 / T-872: each idea family's rule basis and latest measured edge (read-only; changes nightly at most)
    familyEvidence: {url: `${API_BASE}/family-evidence`, ms: 600000, lane: 'later'},
    // T-1401: the NIFTY side KPI (the SAME source key desk-watch.js polls: no extra request)
    watch: {url: `${API_BASE}/desk/watch`, ms: 15000},
    // alert-acks.js's source: which alert groups are acknowledged / snoozed
    acks: {url: `${API_BASE}/alerts/acks`, ms: 60000},
    // R-101 (T-1601: the React Desk reads it too): the daily new-idea alert cap (alert-acks.js polls the same url)
    alertCap: {url: `${API_BASE}/ui-prefs/alert-cap`, ms: 60000},
  });
  module.exports = Object.freeze({API_BASE, SOURCES});
})();
