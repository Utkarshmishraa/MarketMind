// T-3801 (owner 17 Nov 2026: "jump risk ... page is empty"): the Research › Jump risk model. Pure; words and figures
// exactly as the ideas service served them (GET /api/ideas/jump-risk: the after-close job's stored run). Every figure
// says whether it is measured from past day bars or modelled, with its window and sample size; "not enough data" where
// true. The Merton model figures appear only where the server marked them shown (the pricing review found the model
// stable for NIFTY alone). Information only: nothing here is an alert, a gate or a trade.
import {dayRange, dayWords, isoDaysInWords} from '@/lib/ist-format.js';
import {indexEntry} from '@/lib/indices.js';
import {percentOf, signedNumber} from '@/lib/ui-core/money.js';

export const NOT_ENOUGH = 'Not enough data';
export const MEASURED_WORD = 'Measured';
export const MODELLED_WORD = 'Modelled';

const num = v => typeof v === 'number' && Number.isFinite(v);
/** "+1.24%" / "−2.10%" (a signed move), "38.0%" (a share) */
/** A served percent figure (35.5 = 35.5 %) as the share the shared percentOf takes; null stays missing. */
export const frac = v => (num(v) ? v / 100 : null);
const perYear = v => (num(v) ? `${v.toFixed(1)} a year` : '—');

/** The name on screen: an index by its plain name, a stock by its symbol. */
export function nameOf(row) {
  return row.segment === 'INDEX' ? indexEntry(row.symbol)?.label || row.symbol : row.symbol;
}

/** "500 returns, Fri 14 Nov 2025 – Mon 17 Nov" style basis of a measured block. */
export function basisWords(m) {
  if (!m) return '';
  const span = m.from && m.to ? dayRange(m.from, m.to) : '';
  return `${m.n} day returns${span ? `, ${span}` : ''} (window ${m.window_sessions} sessions)`;
}

/** The table rows (already ranked by the server: the largest share of movement from jumps first). */
export function tableRows(body) {
  return (body?.rows || []).map(r => {
    const m = r.measured || {};
    const ok = m.state === 'OK';
    return {key: r.symbol, symbol: r.symbol, name: nameOf(r), segment: r.segment === 'INDEX' ? 'Index' : 'Stock',
      enough: ok, jumpShare: ok ? m.jump_share_pct : null, perYear: ok ? m.jumps_per_year : null,
      worstGap: ok ? m.worst_gap_pct : null, overnight: ok ? m.overnight_share_pct : null,
      volNow: ok ? m.rv_now_pct : null, volRank: ok ? m.rv_percentile : null,
      sample: ok ? `${m.n} returns` : `${NOT_ENOUGH} (${m.n ?? 0} of ${m.need ?? '—'} returns)`,
      hasModel: Boolean(r.model?.shown)};
  });
}

/** The measured rows of one name's card (each value says measured; none when there is not enough data). */
export function measuredRows(row) {
  const m = row?.measured || {};
  if (m.state !== 'OK') {
    return [{key: 'none', label: NOT_ENOUGH,
      value: `${m.n ?? 0} day returns stored; ${m.need ?? 'more'} are needed before any figure is shown.`}, ...leftOutRows(m)];
  }
  const rows = [
    {key: 'share', label: 'Share of movement from jumps', value: percentOf(frac(m.jump_share_pct), 1)},
    {key: 'count', label: 'Jumps', value: `${m.jumps} in ${m.n} sessions (${perYear(m.jumps_per_year)}), beyond ${m.k_sd} robust standard deviations`},
    {key: 'mean', label: 'Average jump size', value: num(m.mean_jump_pct) ? `${percentOf(frac(m.mean_jump_pct), 2)} either way` : 'No jump in the window'},
  ];
  if (num(m.largest_jump_pct)) rows.push({key: 'largest', label: 'Largest jump', value: `${signedNumber(m.largest_jump_pct, 2, '%')} on ${dayWords(m.largest_jump_on)}`});
  if (num(m.worst_gap_pct)) {
    rows.push({key: 'gap', label: 'Worst opening gap', value: `${signedNumber(m.worst_gap_pct, 2, '%')} on ${dayWords(m.worst_gap_on)}`});
    rows.push({key: 'gap-up', label: 'Largest opening gap up', value: `${signedNumber(m.largest_up_gap_pct, 2, '%')} on ${dayWords(m.largest_up_gap_on)}`});
  }
  if (num(m.overnight_share_pct)) rows.push({key: 'overnight', label: 'Movement while the market is shut', value: `${percentOf(frac(m.overnight_share_pct), 1)} (from ${m.overnight_n} opening gaps)`});
  rows.push({key: 'vol', label: 'Volatility now', value: `${percentOf(frac(m.rv_now_pct), 1)} a year over the last ${m.rv_sessions} sessions; above ${percentOf(frac(m.rv_percentile), 0)} of the ${m.rv_history_n} earlier ${m.rv_sessions}-session values in the window (their middle value ${percentOf(frac(m.rv_median_pct), 1)})`});
  rows.push({key: 'robust', label: 'Volatility without jumps', value: `${percentOf(frac(m.robust_vol_pct), 1)} a year`});
  return [...rows.map(r => ({...r, tag: MEASURED_WORD})), ...leftOutRows(m)];
}

/** The days left out of every figure (a split or bonus day from NSE's own record), with why; no tag (not a figure). */
export function leftOutRows(m) {
  return (m?.left_out || []).map(x => ({key: `out-${x.day}`, label: `Left out: ${dayWords(x.day)}`, value: x.why}));
}

/** The modelled rows (Merton jump model fitted to past returns) when the server shows them; else null with why. */
export function modelBlock(row) {
  const p = row?.model;
  if (!p) return null;
  if (!p.shown) return {shown: false, why: `Model figures not shown: ${p.reason || 'the fit is not stable enough'}.`};
  return {shown: true, basis: `${p.n} day returns${p.from && p.to ? `, ${dayRange(p.from, p.to)}` : ''}; model confidence ${String(p.confidence || '').toLowerCase()}`,
    rows: [
      {key: 'm-rate', label: 'Jumps a year (model)', value: num(p.jumps_per_year) ? p.jumps_per_year.toFixed(1) : '—'},
      {key: 'm-mean', label: 'Average jump (model)', value: signedNumber(p.mean_jump_pct, 2, '%')},
      {key: 'm-sd', label: 'Jump size spread (model)', value: percentOf(frac(p.jump_sd_pct), 2)},
      {key: 'm-vol', label: 'Total volatility (model)', value: `${percentOf(frac(p.total_vol_pct), 1)} a year, ${percentOf(frac(p.jump_variance_share_pct), 1)} of it from jumps`},
    ].map(r => ({...r, tag: MODELLED_WORD}))};
}

/** What the empty state says: what is missing, then the job rows (job-words.js). */
export function emptyReason(body) {
  if (!body) return 'The jump-risk read did not answer.';
  return body.reason || 'No jump-risk figures are stored yet.';
}

/** The settings line under the table ("Measured from the stored day bars; window 500 sessions ...") */
/** The run's own notes (plain sentences the job wrote, ISO days in words). */
export function noteWords(run) {
  return (run?.notes || []).map(n => isoDaysInWords(String(n)));
}

export function settingsWords(run) {
  const s = run?.settings;
  if (!s) return '';
  return `Built after the close of ${dayWords(run.session)}: ${run.measured} names measured, ${run.not_enough} with not enough day bars. `
    + `Window ${s.window_sessions} sessions, at least ${s.min_returns} returns, a jump is a move beyond ${s.jump_k_sd} robust standard deviations; `
    + 'these are first choices, not yet checked against outcomes.';
}
