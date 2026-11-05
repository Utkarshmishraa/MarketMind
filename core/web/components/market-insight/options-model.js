// T-1402 (T-1394 section 6.4), T-2507 (design 8.2: "Where are option positions building?"): the Options page's KPI strip
// and card summaries, from the ONE read of /api/market-data/oi/analytics/{symbol} (plus the shared atm-signals read for
// the near-price signals). Pure: no fetch, no React; every figure comes from the Insight service (model.js only picks and
// words them). The spot price is never a KPI here: index prices live only in the header strip; `spot_price` only places
// the ladder's spot line and the distances. Plain words on the face ("positions", never OI / PCR / ATM: those terms are in
// the drawers); the largest open interest is crowding, never support or resistance.
import { buildupCounts, pcrWindows } from './model';
import { BUILDUP_KEYS } from './lib/labels';
import { chainWalls, positionWords } from '@/lib/option-context';
import { expiryWords } from '@/lib/market-calendar';
import { fixed } from '@/lib/ui-core/money.js';
import { istDate } from '@/lib/ist-format.js';
import { numberText } from '@/lib/ui-core/fact-format.js';
import { isNum, strike as fmtStrike } from './lib/format';
import { LAST_SESSION_SOURCE, lastSessionLabel } from '@/lib/last-session';

const WALLS_CAVEAT = 'No evidence that the largest-OI strike acts as support or resistance: OI shows where contracts are open, not who holds them.';
const word = v => String(v || '').replace(/_/g, ' ').toLowerCase();

/** "more puts" / "more calls" / "even": the ratio in words (arithmetic, not a signal). */
export function pcrWords(pcr) {
  if (!isNum(pcr)) return '';
  const lean = pcr - 1;   // puts per call minus one: arithmetic, not a band (T-898 M4: no PCR cut-off in a component)
  if (Math.abs(lean) < 0.005) return 'even';
  return lean > 0 ? 'more puts' : 'more calls';
}

/**
 * The five KPIs (design 8.2): Nearest strike (with its expiry), Most put positions at, Most call positions at, Puts vs
 * calls · near price, Expected move by expiry. `oiQuery` is {data, error, loading}; `closed` = the session is not open
 * (ages say "close"); `expiry` = lib/market-calendar expiryInfo of the chain's expiry; `withheld` = the demo rule withholds
 * the data (why).
 */
/** T-2570: each Options KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do
 *  when it is amber or red. Plain words only, no market codes (tests/t2567-kpi-help.test.js). */
export const OPTIONS_KPI_HELP = Object.freeze({
  atm: 'The strike price nearest the index price now, with its expiry, from the option chain read from Kite. Amber means today is expiry day: option prices can move very fast near the close.',
  puts: 'The strike where traders hold the most put options, from the option chain read from Kite: crowding, not a floor. It is context only and never red; read it with the positions on each strike below.',
  calls: 'The strike where traders hold the most call options, from the option chain read from Kite: crowding, not a ceiling. Amber means its lead over the next strike is small, so read it as a weak marker.',
  pcr: 'Open put positions divided by open call positions on the strikes near the price, from the option chain read from Kite. It is context only and never red; a high number can mean put selling or put buying for protection, so no level is a signal.',
  straddle: 'How far the index may move by expiry as option prices pay for it: the call plus put price at the nearest strike, from the option chain. It is never red; it is the market’s price, not a forecast.',
});

export function optionsKpis({ symbol, oiQuery, staleAfter = null, closed = false, expiry = null, withheld = '' }) {
  const oi = oiQuery?.data || null;
  const w = chainWalls(oi);   // T-2507 audit M9: the one walls reader
  const asOf = oi?.timestamp || null;
  const common = { asOf, staleAfterS: isNum(staleAfter) ? staleAfter : undefined, closed };
  const reason = withheld || (oiQuery?.error ? `positions not readable: ${oiQuery.error}` : oi ? '' : 'positions not read yet');
  const loading = !withheld && Boolean(oiQuery?.loading) && !oi;
  const src = f => `${symbol} option chain read from Kite: ${f}`;
  const kpi = (id, label, value, extra) => {
    const missing = Boolean(withheld) || value === null || value === undefined;
    return { id, label, ...common, ...extra, value: missing ? null : value, loading,
      ...(missing ? { reason: reason || 'not in the option chain read' } : {}) };
  };
  const lastSession = oi?.source === LAST_SESSION_SOURCE;
  const st = oi?.straddle || {};
  return [
    kpi('atm', 'Nearest strike', isNum(oi?.atm_strike) ? fmtStrike(oi.atm_strike) : null, {
      // T-1086: off-market with no live Kite read the service answers from the last recorded session: say so on the
      // tile and which session in the drawer. T-2507 (design 8.4): the expiry in words ("Expires today", "Expires tomorrow")
      change: lastSession ? 'last session' : expiryWords(expiry) || (oi?.expiry ? `expires ${expiry?.label || istDate(`${oi.expiry}T12:00:00+05:30`)}` : ''),
      state: expiry?.isExpiryDay && !lastSession ? 'act' : 'info',
      help: OPTIONS_KPI_HELP.atm,
      detail: lastSession ? `Market closed and no live Kite read: ${lastSessionLabel(oi.last_session?.date || oi.timestamp)}, from its last recorded option chain.` : undefined,
      source: src('the strike nearest the index price and its expiry') }),
    kpi('puts', 'Most put positions at', w.put ? fmtStrike(w.put.strike) : null, {
      change: word(w.put?.strength), state: 'info',
      help: OPTIONS_KPI_HELP.puts,
      source: src('the strike with the most open put positions and how far it leads') }),
    kpi('calls', 'Most call positions at', w.call ? fmtStrike(w.call.strike) : null, {
      change: word(w.call?.strength), state: w.call?.weak ? 'act' : 'info',
      help: OPTIONS_KPI_HELP.calls,
      source: src('the strike with the most open call positions and how far it leads') }),
    kpi('pcr', 'Puts vs calls · near price', isNum(oi?.pcr) ? fixed(oi.pcr, 2) : null, {
      change: pcrWords(oi?.pcr), state: 'info',
      help: OPTIONS_KPI_HELP.pcr,
      source: src('open put positions divided by open call positions on the strikes near the price') }),
    kpi('straddle', 'Expected move by expiry', isNum(st.combined_premium) ? `±${fixed(st.combined_premium, 1)}` : null, {
      unit: 'pts', change: isNum(st.decay_pct) ? `down ${fixed(st.decay_pct, 1)}% today` : word(st.status), state: 'info',
      help: OPTIONS_KPI_HELP.straddle,
      detail: `Strike ${isNum(st.atm_strike) ? fmtStrike(st.atm_strike) : 'not reported'}. The change is its fall since the session's first snapshot. Status: ${word(st.status) || 'not reported'}.`,
      source: src('the call plus put price at the nearest strike and its fall since the first snapshot today') }),
  ];
}

/** "What this means": one line on the face (the gap between the crowded strikes, in plain words); the strikes themselves
 *  and puts vs calls are KPI tiles (one home per fact, T-2507 L), so they are only in the card's drawer with the caveat. */
export function crowdingWords(oi) {
  const w = chainWalls(oi);
  if (!w.put || !w.call) return null;
  const gap = isNum(w.rangePts) ? w.rangePts : Math.abs(w.call.strike - w.put.strike);
  const pcr = isNum(oi?.pcr) ? ` Puts vs calls ${fixed(oi.pcr, 2)}: ${pcrWords(oi.pcr)}.` : '';
  return {
    lead: `Option sellers and buyers are crowding ${numberText(gap)} points apart: the gap between the most put and the most call positions.`,
    more: `Most put positions at ${numberText(w.put.strike)}, most call positions at ${numberText(w.call.strike)}.${pcr}`,
    caveat: w.caveat || WALLS_CAVEAT,
  };
}

/** T-2582: the two ATM ±2 cards' reserved boxes: the Change in positions card's mirror rows (ATM ±2 = 5 strikes) and the
 *  Near-price signals card's line slots. The loading skeleton, the answer and a failed or empty answer fill the same box. */
export const ATM_ROWS = 5;
export const SIGNAL_LINES = 4;

// strongest first: new positions, then closing ones
const SIGNAL_ORDER = ['SHORT_BUILDUP', 'LONG_BUILDUP', 'SHORT_COVERING', 'LONG_UNWINDING'];
/**
 * Near-price signals in plain words (design 8.2: "Calls being written at 24,500"), one line per side and class over the
 * strikes the service classed (ATM ±2), from lib/option-context positionWords; unclassified strikes are left out.
 * -> {strikes, pcr, lines: [{key, leg, text}]}; null without the near-price read.
 */
export function nearPriceSignals(entry, oi) {
  if (!entry) return null;
  const counts = buildupCounts(entry);
  const pcr = pcrWindows(entry, oi);
  const lines = [];
  for (const cls of SIGNAL_ORDER.filter(k => BUILDUP_KEYS.includes(k))) {
    for (const [leg, side] of [['CE', counts.ce], ['PE', counts.pe]]) {
      const strikes = side[cls] || [];
      if (!strikes.length) continue;
      lines.push({ key: `${leg}-${cls}`, leg, text: `${positionWords(leg, cls)} at ${strikes.map(k => numberText(k)).join(', ')}` });
    }
  }
  return { strikes: counts.strikes, pcr: isNum(pcr.corridor) ? fixed(pcr.corridor, 2) : null, lines, counts };
}
