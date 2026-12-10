// T-1402 (T-1394 section 6.4), T-2507 (design 8.2: "Where are option positions building?"): the Options page's KPI strip
// and card summaries, from the ONE read of /api/market-data/oi/analytics/{symbol} (plus the shared atm-signals read for
// the near-price signals). Pure: no fetch, no React; every figure comes from the Insight service (model.js only picks and
// words them). The spot price is never a KPI here: index prices live only in the header strip; `spot_price` only places
// the ladder's spot line and the distances. Plain words on the face ("positions", never OI / PCR / ATM: those terms are in
// the drawers); the largest open interest is crowding, never support or resistance.
import { buildupCounts, chainLeg, pcrWindows } from './model';
import { ivCardFact } from './lib/charts';
import { BUILDUP_KEYS } from './lib/labels';
import { chainWalls, positionWords } from '@/lib/option-context';
import { expiryWords } from '@/lib/market-calendar';
import { exactMoney, fixed } from '@/lib/ui-core/money.js';
import { istDate } from '@/lib/ist-format.js';
import { numberText } from '@/lib/ui-core/fact-format';
import { isNum, strike as fmtStrike } from './lib/format';
import { LAST_SESSION_SOURCE, lastSessionLabel } from '@/lib/last-session';
import { NOT_LIVE, NO_TRADES, readMark } from './lib/read-marks';

export const WALLS_CAVEAT = 'Crowding, not support or resistance: OI shows open contracts, not who holds them.';
const word = v => String(v || '').replace(/_/g, ' ').toLowerCase();

/** "more puts" / "more calls" / "even": the ratio in words (arithmetic, not a signal). */
export function pcrWords(pcr) {
  if (!isNum(pcr)) return '';
  const lean = pcr - 1;   // puts per call minus one: arithmetic, not a band (T-898 M4: no PCR cut-off in a component)
  if (Math.abs(lean) < 0.005) return 'even';
  return lean > 0 ? 'more puts' : 'more calls';
}

/** T-4002 (live 17 Nov 2026, Midcap NIFTY: '0.77 · nearest ±5 strikes: 1.25 · more calls', the word of the whole chain
 *  beside the near ratio, which says more puts): each ratio carries its own word. The whole chain's word first (it
 *  reads with the tile's value), then the near ratio with its own in brackets. */
export function pcrLine(pcr, atm5) {
  const nearWord = pcrWords(atm5);
  const near = isNum(atm5) ? `${PCR_ATM5_WORDS}: ${fixed(atm5, 2)}${nearWord ? ` (${nearWord})` : ''}` : '';
  return [pcrWords(pcr), near].filter(Boolean).join(' · ');
}

/**
 * The five KPIs (design 8.2): Nearest strike (with its expiry), Most put positions at, Most call positions at, Puts vs
 * calls (all recorded strikes, and the nearest ±5 strikes when read), Straddle premium · nearest strike. `oiQuery` is {data, error, loading}; `closed` = the session is not open
 * (ages say "close"); `expiry` = lib/market-calendar expiryInfo of the chain's expiry; `withheld` = the demo rule withholds
 * the data (why).
 */
/** T-2570: each Options KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do
 *  when it is amber or red. Plain words only, no market codes (tests/t2567-kpi-help.test.js). */
export const OPTIONS_KPI_HELP = Object.freeze({
  atm: 'Strike nearest the index, from Kite’s option chain. Amber: expiry day, prices move fast.',
  puts: 'Strike with the most open puts, from Kite’s option chain: crowding, not a floor. Never red.',
  calls: 'Strike with the most open calls, from Kite’s option chain. Amber: small lead, a weak marker.',
  pcr: 'Open puts ÷ open calls from Kite’s chain: all recorded strikes, nearest ±5 when read. Never red.',
  straddle: 'Call + put, nearest strike, from the chain: rough breakeven at expiry before costs. Never red.',
});

/** The windows of the puts-vs-calls figures (options.py analytics(): pcr = ALL_RECORDED, the quoted ATM ±20 strikes;
 *  pcr_atm_5 = ATM ±5, said as the nearest ±5 strikes) and the straddle's plain meaning: one home for the words. KPI faces
 *  and help carry no market codes (tests/support/plain-words-guard), so the tile says "nearest strike", not ATM. */
export const STRADDLE_LABEL = 'Straddle premium · nearest strike';
export const PCR_ALL_WORDS = 'all recorded strikes';
export const PCR_ATM5_WORDS = 'nearest ±5 strikes';
export const STRADDLE_DETAIL = 'approximate breakeven distance at expiry before costs';

/**
 * T-3981 (live 17 Nov 2026: BANKEX's nearest expiry had 0 open positions on 70100-70400 both sides, yet the tiles stated
 * its crowded strikes, puts vs calls and straddle as facts): true when no strike within `steps` strikes of the nearest
 * strike has open positions on BOTH calls and puts, so the chain is not being traded near the price and every figure
 * derived from it is old quotes or far strikes. From the read's own per-strike rows (strike_comparison); false when
 * they are not read.
 */
export function untradedNearPrice(oi, steps = 2) {
  if (oi?.near_price?.state === NO_TRADES) return true;   // the service's own answer (market-data near_price), when it serves one
  const rows = Array.isArray(oi?.strike_comparison) ? oi.strike_comparison.filter(r => isNum(r?.strike)) : [];
  if (!isNum(oi?.atm_strike) || rows.length < 2) return false;
  const ks = [...new Set(rows.map(r => r.strike))].sort((a, b) => a - b);
  const step = Math.min(...ks.slice(1).map((k, i) => k - ks[i]));
  const near = rows.filter(r => Math.abs(r.strike - oi.atm_strike) <= steps * step + 1e-9);
  return near.length > 0 && !near.some(r => r.ce_oi > 0 && r.pe_oi > 0);
}
export const NOT_TRADED = 'No trades near the price: no open positions on both sides there';
/** T-4019: what the cards say instead of crowded strikes, a ratio or a straddle on such a chain. */
export const NOT_TRADED_MORE = 'Crowded strikes, puts vs calls and the straddle are not stated: far strikes or old quotes only.';
const FROM_POSITIONS = ['puts', 'calls', 'pcr', 'straddle'];

export function optionsKpis({ symbol, oiQuery, staleAfter = null, closed = false, expiry = null, withheld = '' }) {
  const tiles = kpiTiles({ symbol, oiQuery, staleAfter, closed, expiry, withheld });
  if (withheld) return tiles;
  // T-3980 / T-3981 (web part): the service's own mark (no_direction, near_price, the chain's freshness) first, then the
  // page's own reading of the per-strike rows (an older answer carries neither)
  const oi = oiQuery?.data;
  const mark = readMark(oi);
  if (mark?.word === NO_TRADES || untradedNearPrice(oi)) {
    const why = mark?.word === NO_TRADES && mark.reason ? `${NOT_TRADED}: ${mark.reason}` : NOT_TRADED;
    return tiles.map(k => (FROM_POSITIONS.includes(k.id)
      ? { ...k, value: 'Not traded', unit: undefined, change: 'near price', state: 'act', reason: NOT_TRADED, detail: why } : k));
  }
  if (mark?.word === NOT_LIVE) {
    // the figures stay, each marked old: the tile's own stale chip says so, the reason is in its drawer
    return tiles.map(k => (k.value === null ? k
      : { ...k, stale: true, state: k.state === 'info' ? 'act' : k.state, detail: [k.detail, `${mark.label}: ${mark.reason || 'the quotes are old'}`].filter(Boolean).join(' · ') }));
  }
  return tiles;
}

function kpiTiles({ symbol, oiQuery, staleAfter, closed, expiry, withheld }) {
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
  // T-4191 (live 19 Nov 2026, NIFTY FPI 150: 'Most put positions at 1570 clear' and 'Most call positions at 1570 clear'):
  // the same strike on both tiles is not two clear walls but one crowded strike: each tile says so instead of 'clear'
  const sameWall = Boolean(w.put && w.call && w.put.strike === w.call.strike);
  return [
    kpi('atm', 'Nearest strike', isNum(oi?.atm_strike) ? fmtStrike(oi.atm_strike) : null, {
      // T-1086: off-market with no live Kite read the service answers from the last recorded session: say so on the
      // tile and which session in the drawer. T-2507 (design 8.4): the expiry in words ("Expires today", "Expires tomorrow")
      change: lastSession ? 'last session' : expiryWords(expiry) || (oi?.expiry ? `expires ${expiry?.label || istDate(`${oi.expiry}T12:00:00+05:30`)}` : ''),
      state: expiry?.isExpiryDay && !lastSession ? 'act' : 'info',
      help: OPTIONS_KPI_HELP.atm,
      detail: lastSession ? `Market closed · last recorded chain: ${lastSessionLabel(oi.last_session?.date || oi.timestamp)}` : undefined,
      source: src('the strike nearest the index price and its expiry') }),
    kpi('puts', 'Most put positions at', w.put ? fmtStrike(w.put.strike) : null, {
      change: sameWall ? 'same strike as most calls' : word(w.put?.strength), state: sameWall ? 'act' : 'info',
      help: OPTIONS_KPI_HELP.puts,
      source: src('the strike with the most open put positions and how far it leads') }),
    kpi('calls', 'Most call positions at', w.call ? fmtStrike(w.call.strike) : null, {
      change: sameWall ? 'same strike as most puts' : word(w.call?.strength), state: sameWall || w.call?.weak ? 'act' : 'info',
      help: OPTIONS_KPI_HELP.calls,
      source: src('the strike with the most open call positions and how far it leads') }),
    kpi('pcr', `Puts vs calls · ${PCR_ALL_WORDS}`, isNum(oi?.pcr) ? fixed(oi.pcr, 2) : null, {
      change: pcrLine(oi?.pcr, oi?.pcr_atm_5), state: 'info',
      help: OPTIONS_KPI_HELP.pcr,
      detail: `${PCR_ALL_WORDS}: ${isNum(oi?.pcr) ? fixed(oi.pcr, 2) : 'not reported'} · ${PCR_ATM5_WORDS}: ${isNum(oi?.pcr_atm_5) ? fixed(oi.pcr_atm_5, 2) : 'not reported'}`,
      source: src('open puts divided by open calls over all recorded strikes, and the nearest ±5 strikes when read') }),
    kpi('straddle', STRADDLE_LABEL, isNum(st.combined_premium) ? fixed(st.combined_premium, 1) : null, {
      unit: 'pts', change: isNum(st.decay_pct) ? `down ${fixed(st.decay_pct, 1)}% ${lastSession ? `on ${lastSessionLabel(oi.last_session?.date || oi.timestamp).replace('last session · ', '')}` : 'today'}` : word(st.status), state: 'info',
      help: OPTIONS_KPI_HELP.straddle,
      detail: `Approximate breakeven distance at expiry before costs · strike ${isNum(st.atm_strike) ? fmtStrike(st.atm_strike) : 'not reported'} · change since the first snapshot · status ${word(st.status) || 'not reported'}`,
      source: src('the call plus put price at the nearest strike and its fall since the first snapshot today') }),
  ];
}

/** "What this means": one line on the face (the gap between the crowded strikes, in plain words); the strikes themselves
 *  and puts vs calls are KPI tiles (one home per fact, T-2507 L), so they are only in the card's drawer with the caveat. */
export function crowdingWords(oi) {
  // T-4019: a chain not traded near the price states no crowded strikes and no puts vs calls (the tiles' rule, T-3981)
  if (untradedNearPrice(oi)) return { lead: `${NOT_TRADED}.`, more: NOT_TRADED_MORE, caveat: '' };
  const w = chainWalls(oi);
  if (!w.put || !w.call) return null;
  const gap = isNum(w.rangePts) ? w.rangePts : Math.abs(w.call.strike - w.put.strike);
  const pcr = isNum(oi?.pcr) ? ` Puts vs calls over ${PCR_ALL_WORDS} ${fixed(oi.pcr, 2)}: ${pcrWords(oi.pcr)}.` : '';
  // T-4229: the same strike for both is said once, not as two walls
  const same = w.put.strike === w.call.strike;
  return {
    lead: same ? `Most put and most call positions are at the same strike, ${numberText(w.put.strike)}.` : `Most put and most call positions: ${numberText(gap)} pts apart.`,
    more: same ? `Most put and most call positions are both at ${numberText(w.put.strike)}.${pcr}`
      : `Most put positions at ${numberText(w.put.strike)}, most call positions at ${numberText(w.call.strike)}.${pcr}`,
    caveat: w.caveat || WALLS_CAVEAT,
  };
}

/** T-2582 / T-3218: every reading card's face is one lead line in a box of LEAD_LINES lines; the loading skeleton, the
 *  line and a failed or empty answer fill the same box, so nothing below the card moves when its read lands (CLS 0). */
export const LEAD_LINES = 3;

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

// ── T-3218 (owner 7 Nov 2026: "a user does not understand what to do with this information") ──────────────────────────
// Each Options card leads with ONE plain line a call or put buyer can read at a glance; the reasoning and the raw numbers
// (strike rows, counts, lakh units) are the card's drawer (its title). The lines say what the position changes FIT, never
// who traded (OI does not show who holds a contract) and never a level the index will hold: on our first 10 sessions the
// most crowded strikes held no more often than ordinary strikes (lib/option-context NOT_TESTED), so no line says support
// or resistance. Words only: nothing here is counted by a gate, an approval or a size, and nothing is advice to trade.

// which way each of the service's build-up classes leans for the index (a call priced up = index up, a put priced up =
// index down; writing = selling to open)
const LEAN_OF = Object.freeze({
  CE: { LONG_BUILDUP: 'up', SHORT_COVERING: 'up', SHORT_BUILDUP: 'down', LONG_UNWINDING: 'down' },
  PE: { SHORT_BUILDUP: 'up', LONG_UNWINDING: 'up', LONG_BUILDUP: 'down', SHORT_COVERING: 'down' },
});
// new positions weigh twice closing ones; a side "leans" only when it weighs at least twice the other (wording, not a
// tested cut-off: below it the line says there is no clear lean)
const LEAN_WEIGHT = Object.freeze({ LONG_BUILDUP: 2, SHORT_BUILDUP: 2, SHORT_COVERING: 1, LONG_UNWINDING: 1 });
const CLEAR_LEAN = 2;
const FITS = Object.freeze({
  'CE-LONG_BUILDUP': () => 'buyers expecting a rise',
  'PE-LONG_BUILDUP': () => 'buyers expecting a fall',
  'CE-SHORT_BUILDUP': one => `a bet that the index stays below ${one ? 'it' : 'them'}`,
  'PE-SHORT_BUILDUP': one => `a bet that the index stays above ${one ? 'it' : 'them'}`,
  'CE-SHORT_COVERING': () => 'call sellers getting out as the index rises',
  'PE-SHORT_COVERING': () => 'put sellers getting out as the index falls',
  'CE-LONG_UNWINDING': () => 'call holders getting out',
  'PE-LONG_UNWINDING': () => 'put holders getting out',
});
export const LAST_SESSION_PREFIX = 'Last session · ';
const lowerFirst = t => (t ? t[0].toLowerCase() + t.slice(1) : t);
const strikesText = list => list.map(k => numberText(k)).join(', ');

/** The note under every lead in its drawer: what the line is and is not. */
export const LEAD_NOTE = 'Plain reading of Kite option positions: what changes fit, not who traded. Untested; not advice.';

/**
 * The Near-price signals card's lead (T-3218): the strongest new or closing position near the price in words ("Puts being
 * written at 25,000, which fits a bet that the index stays above it."). The page has one verdict (What to check now), so
 * this line never says which way the index leans (owner 9 Dec 2026); `lean` only ranks the card.
 * `near` = nearPriceSignals(); `closed` = the market is closed (the line is the last session's).
 * -> {lean: 'up' | 'down' | 'mixed', text}; null without classified strikes.
 */
export function nearPriceLead(near, { closed = false, mark = null } = {}) {
  if (!near?.counts) return null;
  const items = [];
  for (const [leg, side] of [['CE', near.counts.ce], ['PE', near.counts.pe]]) {
    for (const cls of SIGNAL_ORDER) {
      const strikes = side?.[cls] || [];
      if (strikes.length) items.push({ leg, cls, strikes, lean: LEAN_OF[leg][cls], weight: LEAN_WEIGHT[cls] * strikes.length });
    }
  }
  if (!items.length) return null;
  const weight = l => items.filter(i => i.lean === l).reduce((n, i) => n + i.weight, 0);
  const top = l => items.filter(i => i.lean === l).sort((a, b) => b.weight - a.weight)[0] || null;
  const said = i => `${lowerFirst(positionWords(i.leg, i.cls))} at ${strikesText(i.strikes)}`;
  const up = weight('up'), down = weight('down');
  const lean = up > 0 && up >= CLEAR_LEAN * down ? 'up' : down > 0 && down >= CLEAR_LEAN * up ? 'down' : 'mixed';
  let text;
  if (lean === 'mixed') text = `Mixed near the price: ${said(top('up'))}, but ${said(top('down'))}.`;
  else {
    const i = top(lean);
    const words = said(i);
    text = `${words[0].toUpperCase()}${words.slice(1)}, which fits ${FITS[`${i.leg}-${i.cls}`](i.strikes.length === 1)}.`;
  }
  // T-3980: a lean read on old quotes or an untraded chain is said as such, never as a plain lean
  if (mark) return { lean: 'mixed', marked: true, text: `Nothing read from these: ${mark.label.toLowerCase()}.${mark.reason ? ` ${mark.reason}.` : ''}` };
  return { lean, text: closed ? `${LAST_SESSION_PREFIX}${text}` : text };
}

// one side "grows faster" when its added positions are at least 1.5 times the other's (wording, not a tested cut-off)
const FASTER = 1.5;
/**
 * The Change in positions today card's lead (T-3218): how calls and puts near the price (the service's ATM ±2 rows)
 * changed over the window, in one plain line. `since` = the window words ("since 09:15 today").
 * -> {text, calls, puts} (the summed changes in units, for the drawer); null without a change figure on any row.
 */
export function changeLead(entry, { since = '', closed = false } = {}) {
  const rows = Array.isArray(entry?.strikes_matrix) ? entry.strikes_matrix : [];
  if (!rows.some(r => isNum(r?.call?.oi_chg) || isNum(r?.put?.oi_chg))) return null;
  const sum = leg => rows.reduce((n, r) => n + (isNum(r?.[leg]?.oi_chg) ? r[leg].oi_chg : 0), 0);
  const calls = sum('call'), puts = sum('put');
  const when = since ? ` ${since}` : '';
  // T-4310 item 2 (live 20 Nov, market closed: 'Puts are being added ...'): a closed market's change is said in the past tense
  const was = (live, past) => (closed ? past : live);
  let text;
  if (calls === 0 && puts === 0) text = `No change in positions near the price${when}.`;
  else if (calls <= 0 && puts <= 0) text = `Positions near the price ${was('are being closed', 'were closed')} on both sides${when}: traders ${was('are getting', 'got')} out.`;
  else if (puts <= 0) text = `Calls ${was('are being added', 'were added')} and puts cut near the price${when}.`;
  else if (calls <= 0) text = `Puts ${was('are being added', 'were added')} and calls cut near the price${when}.`;
  else {
    const [big, small, bigName, smallName] = puts > calls ? [puts, calls, 'Puts', 'calls'] : [calls, puts, 'Calls', 'puts'];
    text = big / small >= FASTER
      ? `${bigName} ${was('growing', 'grew')} ${fixed(big / small, 1)}x faster than ${smallName} near the price${when}.`
      : `Calls and puts ${was('are growing', 'grew')} at about the same pace near the price${when}.`;
  }
  return { text: closed ? `${LAST_SESSION_PREFIX}${text}` : text, calls, puts };
}

/**
 * The What this means card's lead (T-3218): how far the index is from the most crowded put and call strikes, in points
 * (the strikes themselves are the KPI tiles': one home per fact). Without a live spot (frozen or not read) it says the
 * gap between them. -> {text}; null without both strikes.
 */
export function roomLead(oi, { spot = null } = {}) {
  if (untradedNearPrice(oi)) return { text: `${NOT_TRADED}. No room to a crowded strike is stated.`, untraded: true };   // T-4019
  const w = chainWalls(oi);
  if (!w.put || !w.call) return null;
  if (!isNum(spot)) {
    const gap = isNum(w.rangePts) ? w.rangePts : Math.abs(w.call.strike - w.put.strike);
    return { text: `The most put and the most call positions sit ${numberText(gap)} points apart.` };
  }
  const toCalls = Math.round(w.call.strike - spot), toPuts = -Math.round(w.put.strike - spot);
  if (toCalls <= 0) return { text: toCalls === 0 ? 'The index is at the strike with the most call positions.'
    : `The index is ${numberText(-toCalls)} pts above the strike with the most call positions.` };
  if (toPuts <= 0) return { text: toPuts === 0 ? 'The index is at the strike with the most put positions.'
    : `The index is ${numberText(-toPuts)} pts below the strike with the most put positions.` };
  return { text: `Room: ${numberText(toCalls)} pts up to most calls, ${numberText(toPuts)} pts down to most puts.` };
}

/**
 * The Volatility by strike card's lead (T-3218): what the contract last traded at, per unit and per lot, and its model
 * volatility (or when it fills). `contract` = {strike, type} (the picked one; else the nearest strike's call); `waiting` =
 * the shared before-the-open line. -> {text}; null without a chain.
 */
export function costLead(chain, { contract = null, lotSize = null, waiting = '', mark = null } = {}) {
  if (!chain) return null;
  const marked = text => ({ text: mark ? `${text} ${mark.short}` : text });   // T-3980: old quotes or no trades near the price: said on the card
  const c = contract || (isNum(chain.atm_strike) ? { strike: chain.atm_strike, type: 'CE' } : null);
  if (!c) return { text: 'No strike in the loaded option chain yet.' };
  const name = `${numberText(c.strike)} ${c.type === 'PE' ? 'put' : 'call'}`;
  const leg = chainLeg(chain, c.strike, c.type);
  const ltp = isNum(leg?.lastPrice) ? leg.lastPrice : null;
  const iv = ivCardFact(chain, waiting).value;
  const vol = iv && iv !== '—' ? `Volatility ${iv} (model).` : waiting ? `Volatility: ${lowerFirst(waiting)}.` : 'Volatility not in the loaded chain yet.';
  if (ltp === null) return marked(`${name}: no traded price in the loaded chain yet. ${vol}`);
  const lot = isNum(lotSize) && lotSize > 0 ? `, ${numberText(ltp * lotSize, '₹')} for one lot of ${numberText(lotSize)}` : '';
  return marked(`${name}: last traded ${exactMoney(ltp)}${lot}. ${vol}`);
}
