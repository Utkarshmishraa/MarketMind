// 8 Oct 2026 (live-demo rule, user + board): no dummy / demo / sample / replay data on any MIA screen while the market
// is live. ONE shared answer for the whole client, from the Orchestrator's GET /api/orchestrator/test-mode (its session
// engine + the NSE holiday calendar + session_schedule.yaml, so no clock literals here):
//   available: TEST / demo data may be shown (outside market hours only), always labelled TEST / DEMO DATA;
//   otherwise a screen whose only data is demo-flagged shows an honest "no live data yet — reason" state.
// Fails closed: no status (Orchestrator unreachable, old build) means live data only.

export const TEST_LABEL = 'TEST / HISTORICAL REPLAY';
export const TEST_MODE_PATH = '/api/orchestrator/test-mode';

/** @param {any} status the /test-mode body (or null) -> {available, marketLive, reason, label} */
export function testGate(status) {
  if (!status || typeof status !== 'object') {
    return {available: false, marketLive: null, label: TEST_LABEL,
      reason: 'TEST / demo data is off: the Orchestrator has not reported the market session (live data only).'};
  }
  const available = status.available === undefined ? status.active === true : status.available === true;
  const why = String(status.reason || 'UNKNOWN').toLowerCase().replace(/_/g, ' ');
  return {available, marketLive: typeof status.market_live === 'boolean' ? status.market_live : null,
    label: status.label || TEST_LABEL, reason: available ? '' : (status.disabled_reason || `TEST / demo data is off: ${why}.`)};
}

/**
 * What a screen does with a payload its source flagged DEMO / SIMULATED / REPLAY.
 * @returns {{show: boolean, label: string, empty: string}} show=false: render nothing from it and say `empty` instead.
 */
export function demoPolicy(isDemo, status) {
  if (!isDemo) return {show: true, label: '', empty: ''};
  const g = testGate(status);
  if (g.available) return {show: true, label: 'DEMO DATA', empty: ''};
  return {show: false, label: '', empty: `No live data yet: the source sent demo data, which is withheld during market hours. ${g.reason}`.trim()};
}
