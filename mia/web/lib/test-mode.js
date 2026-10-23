// 8 Oct 2026 (live-demo rule, user + board): no dummy / demo / sample / replay data on any MIA screen while the market
// is live. ONE shared answer for the whole client, from the Orchestrator's GET /api/orchestrator/test-mode (its session
// engine + the NSE holiday calendar + session_schedule.yaml, so no clock literals here), through desk-format.js testGate:
//   available: TEST / demo data may be shown (outside market hours only), always labelled TEST / DEMO DATA;
//   otherwise a screen whose only data is demo-flagged shows an honest "no live data yet — reason" state.
// Fails closed: no status (Orchestrator unreachable, old build) means live data only.

export const TEST_MODE_PATH = '/api/orchestrator/test-mode';
// T-1607: the gate itself (available / reason / label) is desk-format.js testGate, the ONE gate both Desks and every
// page use (hooks/useTestMode).

/**
 * What a screen does with a payload its source flagged DEMO / SIMULATED / REPLAY.
 * @returns {{show: boolean, label: string, empty: string}} show=false: render nothing from it and say `empty` instead.
 */
export function demoPolicy(isDemo, status) {
  if (!isDemo) return {show: true, label: '', empty: ''};
  return {show: false, label: '', empty: 'No live data: the source returned simulated data, which is disabled in the application.'};
}
