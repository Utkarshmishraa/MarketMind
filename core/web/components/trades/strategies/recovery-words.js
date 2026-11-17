// Owner 15 Nov 2026: the plain words of the "Chance to recover by expiry" card (pure; the card and its test read them).
// Every figure comes from the trades service's workbench read (math.recovery of GET /api/trades/personal/strategy-workbench:
// shared.contracts.strategy_math.recovery); nothing is computed here but its wording. Unknown is said as unknown with its
// reason, never 0. Market-implied odds are labelled as such, never a forecast; the card is information only, no advice.
import {exactMoney, percentOf} from '@/lib/ui-core/money.js';
import {istClock, istDateTime} from '@/lib/ist-format.js';

export const RECOVERY_TITLE = 'Breakeven and odds by expiry';   // T-3811: neutral (it was 'to recover' on a winning trade too)
export const INFO_LINE = 'Information only: what the option prices imply, not advice. Nothing here places an order.';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const level = v => (isNum(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 2}) : 'unknown');
const pts = v => `${level(Math.abs(v))} point${Math.abs(v) === 1 ? '' : 's'}`;
const unknown = part => `unknown (${part?.reason || 'not stated'})`;
// T-3811 (live 17 Nov: "barrier approximation (reflection principle, no drift)"): the model's name stays out of the card
const plainLabel = label => (label ? String(label).replace(/^[^:]*\b(approximation|principle)\b[^:]*:\s*/i, '') : null);

/** "Live · 11:00 IST" in session; off-market "Market closed: last good values from 13 Nov, 15:29". */
export function statusWords(rec) {
  const at = rec?.underlying?.at || rec?.at;
  if (rec?.market_open === false) return `Market closed: last good values from ${istDateTime(at) || 'an unknown time'}`;
  if (rec?.quality === 'STALE') return `Prices are late: values from ${istClock(at) || 'an unknown time'} IST`;
  return `Live · ${istClock(rec?.at) || 'time unknown'} IST`;
}

/** "Breakeven at expiry 25,150: 250 points (1.0%) above NIFTY now (24,900)". */
export function breakevenLine(rec, name = 'the underlying') {
  const be = rec?.breakeven;
  if (!be || !isNum(be.price)) return `Breakeven at expiry: ${unknown(be)}`;
  if (be.past_now) return `Breakeven at expiry ${level(be.price)}: ${name} (${level(rec.underlying?.price)}) is already past it`;
  const where = be.direction === 'UP' ? 'above' : be.direction === 'DOWN' ? 'below' : 'at';
  return `Breakeven at expiry ${level(be.price)}: ${pts(be.points)} (${Math.abs(be.pct)}%) ${where} ${name} now (${level(rec.underlying?.price)})`;
}

/** The odds lines, each with its label. */
export function oddsLines(rec, name = 'the underlying') {
  const finish = rec?.finish_odds, touch = rec?.touch_odds;
  return [
    {key: 'finish', text: `Odds ${name} finishes past breakeven at expiry: ${isNum(finish?.value) ? percentOf(finish.value) : unknown(finish)}`,
      label: rec?.odds_label || null},
    {key: 'touch', text: `Odds ${name} touches breakeven before expiry: ${isNum(touch?.value) ? percentOf(touch.value) : unknown(touch)}`,
      label: touch?.state === 'PAST' ? touch.reason : plainLabel(rec?.touch_label) || null},
  ];
}

/** "Time decay: about ₹120.00 lost per session hour if NIFTY stays here (4.5 session hours to 15:30)". */
export function decayLine(rec, name = 'the underlying') {
  const d = rec?.decay;
  if (!d || !isNum(d.value)) return `Time decay: ${unknown(d)}`;
  const word = d.value < 0 ? 'lost' : 'gained';
  return `Time decay: about ${exactMoney(Math.abs(d.value))} ${word} per session hour if ${name} stays here, at today's IV (${d.hours} session hours to ${istClock(d.until)})`;
}

/** The three move lines: stays here, one average day's range your way, the same against you; each with the P&L at expiry. */
export function moveLines(rec, name = 'the underlying') {
  const lines = Array.isArray(rec?.lines) ? rec.lines : [];
  const by = Object.fromEntries(lines.map(l => [l.key, l]));
  // T-3811 (live 17 Nov: "If NIFTY stays here: -₹3,155.75 at expiry" on a trade +₹7,033 now): the P&L at expiry is from
  // your entry, said so, beside what it is now
  const nowPnl = isNum(rec?.pnl_now) ? `, against ${exactMoney(rec.pnl_now, {sign: true})} now` : '';
  const at = l => (isNum(l?.pnl) ? `${exactMoney(l.pnl, {sign: true})} from your entry at expiry` : unknown(l));
  const move = l => (isNum(l?.move_points) ? ` (${l.move_points > 0 ? '+' : '−'}${pts(l.move_points)} to ${level(l.spot)})` : '');
  return [
    {key: 'stay', text: `If ${name} stays here (${level(by.stay?.spot)}): ${at(by.stay)}${isNum(by.stay?.pnl) ? nowPnl : ''}`},
    {key: 'your_way', text: `If it moves 1 average day's range your way${move(by.your_way)}: ${at(by.your_way)}`},
    {key: 'against', text: `If it moves 1 average day's range against you${move(by.against)}: ${at(by.against)}`},
  ];
}

/** The whole card as plain lines (null when the service sent no recovery part). */
export function recoveryWords(rec, name) {
  if (!rec || typeof rec !== 'object') return null;
  const who = name || 'the underlying';
  // UI spec TO9: off-market an unknown read is one line that says the market is closed, never a bare "Unknown"
  // (the last close of the underlying is the trades service's to send: reported to the lead as a data defect)
  if (rec.state !== 'ok') {
    const why = rec.reason || 'not read';
    return {status: null, unavailable: rec.market_open === false ? `Market closed: not known until the underlying has a price (${why})` : `Not known: ${why}`,
      lines: [], moves: []};
  }
  return {
    status: statusWords(rec), unavailable: null,
    lines: [{key: 'breakeven', text: breakevenLine(rec, who)}, ...oddsLines(rec, who), {key: 'decay', text: decayLine(rec, who),
      label: rec.decay?.label ? 'modelled at today\'s implied volatility' : null}],
    moves: moveLines(rec, who), basis: (rec.lines || []).find(l => l.basis)?.basis || null,
  };
}
