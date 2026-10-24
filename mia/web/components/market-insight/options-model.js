// T-1402 (T-1394 section 6.4): the Options page's KPI strip and card summaries, from the ONE read of
// /api/market-insight/oi/analytics/{symbol} (plus the shared atm-signals read for the near-the-money card). Pure: no
// fetch, no React; every figure comes from the Insight service (model.js only picks and words them). The spot price is
// never a KPI here: index prices live only in the Market & status panel; `spot_price` only places the ladder's spot line
// and the distances. Plain words, honest labels: the largest OI is crowding, never support or resistance.
import { buildupCounts, countsShort, pcrWindows, shortDate } from './model';
import { fixed, isNum, strike as fmtStrike } from './lib/format';
import { LAST_SESSION_SOURCE, lastSessionLabel } from '@/lib/last-session';

const WALLS_CAVEAT = 'No evidence that the largest-OI strike acts as support or resistance: OI shows where contracts are open, not who holds them.';
const word = v => String(v || '').replace(/_/g, ' ').toLowerCase();
const round = v => (isNum(v) ? Math.round(v) : null);

/** "more puts" / "more calls" / "even": the ratio in words (arithmetic, not a signal). */
export function pcrWords(pcr) {
  if (!isNum(pcr)) return '';
  const lean = pcr - 1;   // puts per call minus one: arithmetic, not a band (T-898 M4: no PCR cut-off in a component)
  if (Math.abs(lean) < 0.005) return 'even';
  return lean > 0 ? 'more puts' : 'more calls';
}

/**
 * The six KPIs (spec 6.4 order; the 6th is hidden at 1366 and sits in the 5th's drawer). `oiQuery` is {data, error,
 * loading}; `closed` = the session is not open (ages say "close"); `withheld` = the demo rule withholds the data (why).
 */
export function optionsKpis({ symbol, oiQuery, staleAfter = null, closed = false, expiryDay = false, withheld = '' }) {
  const oi = oiQuery?.data || null;
  const w = oi?.walls || {};
  const asOf = oi?.timestamp || null;
  const common = { asOf, staleAfterS: isNum(staleAfter) ? staleAfter : undefined, closed };
  const reason = withheld || (oiQuery?.error ? `OI not readable: ${oiQuery.error}` : oi ? '' : 'OI not read yet');
  const loading = !withheld && Boolean(oiQuery?.loading) && !oi;
  const src = f => `oi/analytics/${symbol} ${f}`;
  const kpi = (id, label, value, extra) => {
    const missing = Boolean(withheld) || value === null || value === undefined;
    return { id, label, ...common, ...extra, value: missing ? null : value, loading,
      ...(missing ? { reason: reason || 'not in the OI payload' } : {}) };
  };
  const lastSession = oi?.source === LAST_SESSION_SOURCE;
  const st = oi?.straddle || {};
  const pr = oi?.pressure || {};
  return [
    kpi('atm', 'At the money', isNum(oi?.atm_strike) ? fmtStrike(oi.atm_strike) : null, {
      // T-1086: off-market with no live Kite read the service answers from the last recorded session: say so on the
      // tile (it fits the change line) and which session in the drawer
      unit: 'strike', change: lastSession ? 'last session' : expiryDay ? 'expiry day' : oi?.expiry ? `exp ${shortDate(oi.expiry)}` : '',
      state: expiryDay && !lastSession ? 'act' : 'info',
      help: `The strike nearest the index price. The index price itself is in the Market panel on the right.${lastSession
        ? ` Market closed and no live Kite read: ${lastSessionLabel(oi.last_session?.date || oi.timestamp)}, from its last recorded option chain.` : ''}`,
      source: src('atm_strike · expiry') }),
    kpi('puts', 'Most puts at', isNum(w.support_strike) ? fmtStrike(w.support_strike) : null, {
      change: word(w.support_strength), state: 'info',
      help: `The strike with the largest put open interest: option sellers and buyers crowding, not a floor. ${w.caveat || WALLS_CAVEAT}`,
      source: src('walls.support_strike · support_strength') }),
    kpi('calls', 'Most calls at', isNum(w.resistance_strike) ? fmtStrike(w.resistance_strike) : null, {
      change: word(w.resistance_strength), state: String(w.resistance_strength || '').toUpperCase() === 'WEAK' ? 'act' : 'info',
      help: `The strike with the largest call open interest: crowding, not a cap. ${w.caveat || WALLS_CAVEAT}`,
      source: src('walls.resistance_strike · resistance_strength') }),
    kpi('pcr', 'Puts vs calls', isNum(oi?.pcr) ? fixed(oi.pcr, 2) : null, {
      unit: 'PCR', change: pcrWords(oi?.pcr), state: 'info',
      help: 'Put open interest divided by call open interest over the recorded ATM ±20 window. A high ratio can mean put writing or put hedging; no level is a signal.',
      source: src('pcr') }),
    kpi('straddle', 'ATM straddle', isNum(st.combined_premium) ? fixed(st.combined_premium, 1) : null, {
      unit: 'pts', change: isNum(st.decay_pct) ? `decay ${fixed(st.decay_pct, 1)} %` : word(st.status), state: 'info',
      help: `Call plus put premium at the ATM strike${isNum(st.atm_strike) ? ` ${fmtStrike(st.atm_strike)}` : ''}; decay is its fall since the session's first snapshot. Status: ${word(st.status) || 'not reported'}.`,
      source: src('straddle.combined_premium · decay_pct · status') }),
    kpi('share', 'OI share', isNum(pr.call_writer_pressure_pct) && isNum(pr.put_writer_pressure_pct) ? `${round(pr.call_writer_pressure_pct)} / ${round(pr.put_writer_pressure_pct)}` : null, {
      // T-1394 gate: "% call/put" overflowed the KPI at 1673 (value + unit over the card width); C / P is named in the help
      unit: '% C / P', change: word(pr.dominant_side), state: 'info',
      help: 'Share of open interest in calls and in puts over the recorded window. OI does not show who wrote or holds the contracts.',
      source: src('pressure.call_writer_pressure_pct · put_writer_pressure_pct · dominant_side') }),
  ];
}

/** "What this means": the crowding in words, with the caveat (descriptive, never advice). */
export function crowdingWords(oi) {
  const w = oi?.walls;
  if (!w || !isNum(w.support_strike) || !isNum(w.resistance_strike)) return null;
  const pcr = isNum(oi?.pcr) ? ` Puts vs calls ${fixed(oi.pcr, 2)}: ${pcrWords(oi.pcr)}.` : '';
  return {
    lead: `Most put open interest sits at ${fmtStrike(w.support_strike)} and most call open interest at ${fmtStrike(w.resistance_strike)}: option sellers and buyers are crowding there.${pcr}`,
    caveat: w.caveat || WALLS_CAVEAT,
  };
}

/** Near-the-money signals in one line: corridor PCR and the build-up counts per side (as the service classed them). */
export function nearMoneyLine(entry, oi) {
  if (!entry) return null;
  const counts = buildupCounts(entry);
  const pcr = pcrWindows(entry, oi);
  return {
    strikes: counts.strikes,
    pcr: isNum(pcr.corridor) ? fixed(pcr.corridor, 2) : null,
    calls: countsShort(counts.ce), puts: countsShort(counts.pe), counts,
  };
}
