// T-3273: the options alert lane block of a Test a day report (GET /api/ideas/test-day/runs/<id>/report `option_lane`,
// core/backtest/sandbox/lane_check.py block: what the tape expected, what the lane decided and how fast). Pure: every
// count and verdict is the server's; this only names them as glance rows (label, number, one word; the sentence behind
// "?"). SIMULATED: a replayed day; never an order.
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const n = v => (num(v) === null ? '—' : String(v));
const sum = o => Object.values(o || {}).reduce((s, v) => s + (num(v) || 0), 0);

/** {result, tone, rows, fails} of the block; `state: 'none'` before a report, `na` when it could not be built. */
export function optionLaneModel(block) {
  if (!block) return {state: 'none', rows: [], fails: []};
  const fails = Array.isArray(block.fail_reasons) ? block.fail_reasons : [];
  if (block.state !== 'RAN') return {state: 'na', result: 'Fail', tone: 'act', rows: [], fails: fails.length ? fails : ['the lane block was not built']};
  const d = block.delay_s || {};
  const rows = [
    {key: 'expected', label: 'Expected', value: n(block.expected), sentence: `The recorded tape should have triggered ${n(block.expected)} lane decisions in the window.`},
    {key: 'reached', label: 'Reached the lane', value: n(block.reached), sentence: `${n(block.reached)} of them reached the options alert lane.`},
    {key: 'missed', label: 'Missed by the lane', value: n(block.missed), level: block.missed ? 'watch' : undefined, sentence: `${n(block.missed)} expected triggers the lane never decided.`},
    {key: 'refused', label: 'Refused by a check', value: String(sum(block.refused)), sentence: `Refused: ${Object.entries(block.refused || {}).map(([k, v]) => `${k.toLowerCase().replace(/_/g, ' ')} ${v}`).join(', ') || 'none'}.`},
    {key: 'contract', label: 'No eligible contract', value: n(block.no_contract), sentence: `${n(block.no_contract)} had no eligible contract or levels.`},
    {key: 'late', label: 'Seen late', value: n(block.seen_late), sentence: `${n(block.seen_late)} were first seen after their candle.`},
    {key: 'delay', label: 'Typical / slowest delay', value: `${n(d.p50)} / ${n(d.p95)} s`, level: num(d.p95) !== null && num(d.hard) !== null && d.p95 > d.hard ? 'watch' : undefined,
      sentence: `Decision delay p50 ${n(d.p50)} s, p95 ${n(d.p95)} s, max ${n(d.max)} s over ${n(d.n)} decisions; limits ${n(d.target)} / ${n(d.hard)} s. ${block.delay_note || ''}`.trim()},
    {key: 'alerts', label: 'Alerts sent', value: n(block.alerts_sent), sentence: `${n(block.alerts_sent)} alerts sent, ${n(block.outside_window)} outside the window. Evening list: ${block.watchlist || 'not stated'}.`},
  ];
  // UI spec RT5 (16 Nov: a green "Pass" beside 224 of 252 refused): the verdict says what passed, the counts in its tooltip
  const pass = block.result === 'PASS';
  const resultTitle = `The lane check ${pass ? 'passed' : 'failed'}: ${n(block.reached)} of ${n(block.expected)} expected triggers reached the lane, `
    + `${String(sum(block.refused))} were refused by a check (a refusal is a decision), ${n(block.missed)} were missed, ${n(block.alerts_sent)} alerts were sent.`;
  return {state: 'ok', result: pass ? 'Lane check passed' : 'Lane check failed', resultTitle, tone: pass ? 'ok' : 'act', rows, fails};
}
