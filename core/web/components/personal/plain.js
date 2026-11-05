// 9 Oct 2026 (user: "numbers floating everywhere; the user is an inexperienced trader"): the plain-language layer of the
// trade file. Pure functions over the same Tracker payload TradeFile already renders: ONE sentence a beginner can read,
// a small set of key figures (label · value · short basis), a price ladder and one-line meanings of the words used.
// Nothing new is computed that the file did not already show; unknown stays UNKNOWN with its reason, never zero.
import {DASH, displayNameOf, fmtInt, isNum} from '@/lib/personal-trades';
import {plainText} from './plain-basis';
import {tradeRisk} from '@/lib/open-risk';
import levelReaders from '@/lib/position-levels.js';   // T-2050 / T-2513: an open leg's stop, trail and targets (one reader)
import fmtCore from '@/lib/desk-logic/fmt-core.js';   // T-2376: the one per-lot money rule
import {entryStopOf, extendedOf, fmtTradeR, isOption, istHM, stopSourceWord, underlyingLine, UNAVAILABLE, UNAVAILABLE_VALUE, UNKNOWN, UNKNOWN_VALUE} from './model';
const {moneyFromEntry} = fmtCore;
import {isIndexSymbol} from '@/components/chart/quick-contract';   // T-1697: the light module, not the Charts model
import {exactMoney, fixed, sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';
import {istRecentTime} from '@/lib/ist-format';

const n = v => (isNum(v) ? Number(v) : null);
const abs = v => exactMoney(Math.abs(Number(v)));
const rs = v => `₹${fixed(v)}`;
const plural = (k, word) => `${fmtInt(k)} ${word}${Number(k) === 1 ? '' : 's'}`;
const sideOf = p => (String(p.side || '').toUpperCase() === 'SELL' || n(p.quantity) < 0 ? 'SELL' : 'BUY');
const tone = v => (!isNum(v) || Number(v) === 0 ? undefined : Number(v) > 0 ? 'up' : 'down');

function sizeWords(p) {
  const qty = n(p.quantity) == null ? null : Math.abs(n(p.quantity));
  const lot = n(p.lot_size);
  const lots = n(p.lots) ?? (qty != null && lot ? qty / lot : null);
  if (lots != null && Number.isInteger(lots) && qty != null) return `${plural(lots, 'lot')} (${fmtInt(qty)} qty)`;
  return qty != null ? `${fmtInt(qty)} qty` : `a quantity ${UNKNOWN}`;
}

const pnlWords = (v, basis) => (!isNum(v) ? `profit or loss ${UNKNOWN}` : Number(v) === 0 ? `no profit or loss ${basis}` : `${Number(v) > 0 ? 'profit' : 'loss'} ${abs(v)} ${basis}`);

/** One sentence for a closed trade: what you did, at what prices, and what it made after charges, in trade R. */
export function closedSentence(p = {}) {
  const sell = sideOf(p) === 'SELL';
  const name = displayNameOf(p);
  const did = `You ${sell ? 'sold' : 'bought'} ${sizeWords(p)} of ${name} at ${isNum(p.entry_price) ? rs(p.entry_price) : `a price ${UNKNOWN}`} and ${sell ? 'bought back' : 'sold'} at ${isNum(p.exit_price) ? rs(p.exit_price) : `a price ${UNKNOWN}`}`;
  const money = isNum(p.net_since_entry) ? pnlWords(p.net_since_entry, 'after charges') : pnlWords(p.gross_since_entry, `before charges · ${plainText(p.gross_since_entry_basis) || 'basis unavailable'}`);
  const r = isNum(p.r_net) ? fmtTradeR(p.r_net) : isNum(p.r_gross) ? `${fmtTradeR(p.r_gross)} before charges` : `trade R ${UNKNOWN}: no stop recorded at entry`;
  const charges = isNum(p.charges_since_entry) ? `${exactMoney(p.charges_since_entry)} charges (${plainText(p.charges_since_entry_basis) || 'basis unavailable'})`
    : `charges ${UNAVAILABLE}: ${plainText(p.charges_since_entry_reason) || 'Your trade record did not provide a charges reason'}`;
  return `${did} — ${money} (${charges}; ${r}).`;
}

/** One sentence for an open trade: what you hold, the price now and the open P&L (gross: charges come at the exit). */
export function openSentence(p = {}, {stale, lastSync} = {}) {
  const sell = sideOf(p) === 'SELL';
  const did = `You currently hold ${sell ? 'a short position of ' : ''}${sizeWords(p)} of ${displayNameOf(p)} at ${isNum(p.avg_price) ? rs(p.avg_price) : `a price ${UNKNOWN}`} (average).`;
  const pnl = p.gross_since_entry;
  const now = !isNum(p.ltp) ? `The price now is ${UNKNOWN}.`
    : `${stale ? `It was ${rs(p.ltp)} at ${istHM(lastSync) || DASH} (STALE)` : `It is now ${rs(p.ltp)}`} — open ${pnlWords(pnl, 'before charges')}${isNum(p.risk_now?.r_multiple_now) ? ` (${fmtTradeR(p.risk_now.r_multiple_now)})` : ''}.`;
  return `${did} ${now}`;
}

/** "If the price falls to the stop …, you lose about …" from the Tracker's risk at the current stop (charges included). */
export function riskSentence(p = {}) {
  // T-2507 C: the figures are lib/open-risk.js tradeRisk's (the one reader of the money at the stop); this only words them
  const t = tradeRisk(p), why = p.risk_now?.reason;
  const sell = sideOf(p) === 'SELL';
  if (t.state === 'nostop') return {text: 'No stop is set, so the possible loss cannot be measured and no stop alert can fire.', unknown: true};
  // T-2228 (live 29 Oct, RELIANCE NOV 1200 CE: "If the price falls to MIA rule stop 38.15" while the price was 27.70):
  // a price already past the stop (below it for a buy, above it for a short) says the stop is passed, never "if"
  if (t.passed) return {text: `The price ${rs(p.ltp)} is already ${sell ? 'above' : 'below'} ${stopSourceWord(t.source)} ${rs(t.stop)}: the stop has been passed.`, unknown: false, passed: true};
  const where = `If the price ${sell ? 'rises' : 'falls'} to ${stopSourceWord(t.source)} ${rs(t.stop)}`;
  // T-2050 (live 29 Oct, RELIANCE NOV 1200 CE): the result at the stop is directional. With charges unknown the Tracker's
  // gross figure (risk_now.gross_at_stop, before charges) is said as such; a stop past the entry keeps a gain, not a loss.
  if (t.state === 'unknown') {
    if (t.gross === null) return {text: `${where}, the loss is ${UNKNOWN}${why ? ` (${why})` : ''}.`, unknown: true};
    return {text: `${where}, you ${t.gross >= 0 ? 'keep' : 'lose'} about ${abs(t.gross)} before charges (${why ? `charges ${UNKNOWN}: ${why}` : `charges ${UNKNOWN}`}).`, unknown: false};
  }
  if (t.state === 'locked') return {text: `${where}, you keep about ${abs(-t.value)} including charges.`, unknown: false};
  return {text: `${where}, you lose about ${abs(t.value)} including charges.`, unknown: false};
}

/** Owner 5 Nov 2026: the At the stop card's few words, the rupee outcome only (the stop prices are Targets & stop's;
 *  riskSentence is the tooltip): "−₹4,200 if the stop fills", "keeps ₹1,800 at the stop", "−₹3,900 at the stop ·
 *  before charges", "Stop passed", "No stop". Every figure is lib/open-risk.js tradeRisk's. */
export function atStopWords(p = {}, risk = riskSentence(p)) {
  const t = tradeRisk(p);
  if (t.state === 'nostop') return 'No stop';
  if (risk?.passed || t.passed) return 'Stop passed';
  if (t.state === 'ok') return `${sentenceMoney(-t.value, {sign: true})} if the stop fills`;
  if (t.state === 'locked') return `keeps ${sentenceMoney(-t.value)} at the stop`;
  return t.gross === null ? `At the stop ${UNKNOWN_VALUE}` : `${sentenceMoney(t.gross, {sign: true})} at the stop · before charges`;
}

const card = (key, label, value, sub, t, unknown) => ({key, label, value, sub, tone: t, unknown: Boolean(unknown)});

/**
 * T-529 V5: an option's price is its premium; the underlying spot is a different number. The Tracker personal payload
 * sends no underlying price today, so the line says so instead of showing a number that is not there.
 */
export {underlyingLine};

/** The key figures of the trade, in a fixed order: Entry · Now/Exit · Stop · Target · P&L · trade R. */
export function keyCards(p = {}, {open, stale, lastSync, now = Date.now()} = {}) {
  const entryStop = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const opt = isOption(p);
  if (open) {
    const force = levelReaders.positionLevels(p);
    const ruleTargets = force.targets;
    const brokerTargets = (p.broker_gtt?.status === 'AVAILABLE' ? p.broker_gtt.triggers || [] : []).filter(t => t.label === 'TARGET_TRIGGER' && t.covers_position).map(t => t.trigger);
    const brokerStops = (p.broker_gtt?.status === 'AVAILABLE' ? p.broker_gtt.triggers || [] : []).filter(t => t.label === 'STOP_TRIGGER' && t.covers_position);
    const t = brokerTargets.length ? brokerTargets : ruleTargets;
    const pnl = p.gross_since_entry;
    // T-2050: the Stop card is the one stop IN FORCE (your plan > your GTT > MIA rule) with its source; the GTT limit and a
    // tighter MIA trail are facts beside it, never the stop
    const stop = force.stop;
    const moved = isNum(stop) && entryStop.stop != null && Number(stop) !== entryStop.stop;
    const gttLimit = force.source === 'BROKER_GTT' ? brokerStops.filter(t => Number(t.trigger) === stop).map(t => t.price).find(isNum) : undefined;
    return [
      card('entry', 'Entry ₹', isNum(p.avg_price) ? fixed(p.avg_price) : UNKNOWN_VALUE, opt ? 'your average premium' : 'your average price', undefined, !isNum(p.avg_price)),
      {...card('now', opt ? 'Premium now ₹' : 'Now ₹', isNum(p.ltp) ? fixed(p.ltp) : UNKNOWN_VALUE, stale ? `STALE · ${istHM(lastSync) || DASH}` : 'Kite price', stale ? 'act' : undefined, !isNum(p.ltp)),
        spot: opt ? underlyingLine(p, now) : null},
      card('stop', 'Stop ₹', isNum(stop) ? fixed(stop) : UNKNOWN_VALUE,
        isNum(stop) ? [`in force · ${stopSourceWord(force.source)}`, isNum(gttLimit) ? `limit ${fixed(gttLimit)}` : '', moved ? `at entry ${fixed(entryStop.stop)}` : '',
          force.trail ? `${force.trail.word} ${fixed(force.trail.stop)} (not in force)` : ''].filter(Boolean).join(' · ') : 'no stop set', isNum(stop) ? undefined : 'act', !isNum(stop)),
      card('target', 'Target ₹', t[0] != null ? fixed(t[0]) : DASH, t[0] != null ? `T1 (${brokerTargets.length ? 'broker GTT trigger' : 'rule'})${t[1] != null ? ` · T2 ${fixed(t[1])}` : ''}` : 'no rule target'),
      card('pnl', 'P&L now', isNum(pnl) ? exactMoney(pnl, {sign: true}) : UNKNOWN_VALUE, `before charges${isNum(p.pnl_pct) ? ` · ${signedNumber(p.pnl_pct, 2, '%')}` : ''}`, stale ? undefined : tone(pnl), !isNum(pnl)),
      card('r', 'Trade R now', isNum(p.risk_now?.r_multiple_now) ? fmtTradeR(p.risk_now.r_multiple_now).replace(' trade R', '') : UNKNOWN_VALUE, isNum(p.risk_now?.r_multiple_now) ? 'from the stop at entry' : 'no stop recorded at entry', undefined, !isNum(p.risk_now?.r_multiple_now)),
    ];
  }
  const lv = p.levels_at_entry || {};
  const t = Array.isArray(lv.targets) ? lv.targets : [];
  const net = isNum(p.net_since_entry);
  return [
    card('entry', opt ? 'Entry premium ₹' : 'Entry ₹', isNum(p.entry_price) ? fixed(p.entry_price) : UNKNOWN_VALUE, `${sideOf(p) === 'SELL' ? 'sold' : 'bought'}${istHM(p.entry_at) ? ` at ${istHM(p.entry_at)}` : ''}`, undefined, !isNum(p.entry_price)),
    card('exit', opt ? 'Exit premium ₹' : 'Exit ₹', isNum(p.exit_price) ? fixed(p.exit_price) : UNKNOWN_VALUE, `${sideOf(p) === 'SELL' ? 'bought back' : 'sold'}${istHM(p.exit_at) ? ` at ${istHM(p.exit_at)}` : ''}`, undefined, !isNum(p.exit_price)),
    card('stop', 'Stop at entry ₹', entryStop.stop != null ? fixed(entryStop.stop) : UNKNOWN_VALUE, entryStop.stop != null ? stopSourceWord(entryStop.source) : 'none recorded', entryStop.stop != null ? undefined : 'act', entryStop.stop == null),
    card('target', 'Target ₹', t[0] != null ? fixed(t[0]) : DASH, t[0] != null ? `T1 (rule)${t[1] != null ? ` · T2 ${fixed(t[1])}` : ''}` : 'no rule target recorded'),
    card('pnl', 'P&L', net ? exactMoney(p.net_since_entry, {sign: true}) : isNum(p.gross_since_entry) ? exactMoney(p.gross_since_entry, {sign: true}) : `${UNAVAILABLE_VALUE}${p.gross_since_entry_reason ? ` · ${plainText(p.gross_since_entry_reason)}` : ''}`, net ? `net after ${exactMoney(p.charges_since_entry)} charges` : `gross · ${plainText(p.gross_since_entry_basis || p.gross_since_entry_reason) || 'basis unavailable'} · charges ${plainText(p.charges_since_entry_reason) || UNKNOWN}`, tone(net ? p.net_since_entry : p.gross_since_entry), !net && !isNum(p.gross_since_entry)),
    card('r', 'Trade R', isNum(p.r_net) ? fmtTradeR(p.r_net).replace(' trade R', '') : UNKNOWN_VALUE, isNum(p.r_net) ? 'after charges' : 'no stop recorded at entry', tone(p.r_net), !isNum(p.r_net)),
  ];
}

/**
 * The price ladder, highest first: T3, T2, T1, now/exit, entry, stop(s) (a sell is the mirror), then the underlying invalidation (T-532, T-529
 * V2). Each priced rung says what it means for the whole position in ₹ from the entry (gross, before charges). Target
 * slots the MIA rule did not set, and a missing invalidation, keep their place with "—" and the reason. Invalidation is
 * an UNDERLYING level (spot), not a premium, so it sits apart at the bottom with its own unit (T-1537) and no ₹ for the position. Returned only
 * when at least three prices of the trade itself are known.
 */
export function priceLadder(p = {}, {open, now = Date.now()} = {}) {
  const entry = n(open ? p.avg_price : p.entry_price);
  const qty = n(p.quantity) == null ? null : Math.abs(n(p.quantity));
  const sign = sideOf(p) === 'SELL' ? -1 : 1;
  // T-1472 (owner 23 Oct): each level also in rupees per lot (one lot = the exchange lot size, from the payload);
  // T-1529: both from the one money function (personal/model.js moneyFromEntry)
  const lot = n(p.lot_size) != null && n(p.lot_size) > 0 ? n(p.lot_size) : null;
  const fromEntry = v => moneyFromEntry(v, entry, qty, sign);
  const perLot = v => moneyFromEntry(v, entry, lot, sign);
  const entryStop = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const lv = (open ? p.levels : p.levels_at_entry) || null;
  const lvOk = Boolean(lv) && (lv.status == null || lv.status === 'AVAILABLE');
  const lvWhy = !lv ? (open ? 'no rule levels for this leg' : 'no rule levels recorded at entry')
    : `Rule levels ${UNAVAILABLE}${(lv.reasons || []).filter(Boolean).length ? `: ${lv.reasons.filter(Boolean)[0]}` : ''}`;
  const force = open ? levelReaders.positionLevels(p) : null;   // T-2050: the stop in force; a tighter rule trail is its own rung
  const ruleTargets = force ? force.targets : Array.isArray(lv?.targets) ? lv.targets : [];
  const brokerTargets = open && p.broker_gtt?.status === 'AVAILABLE' ? (p.broker_gtt.triggers || []).filter(t => t.label === 'TARGET_TRIGGER' && t.covers_position).map(t => t.trigger) : [];
  const targets = ruleTargets.length ? ruleTargets : brokerTargets;
  const rungs = [];
  // owner 5 Nov 2026 13:05: after every target is reached the plan extends (levels.extended, the Tracker's
  // target_extension); the extended targets are the live ones, and of the extended targets already reached only the
  // highest is listed (a gap through several would otherwise fill the card)
  const ext = open ? extendedOf(p) : null;
  const reachedN = open ? Number(p.level_hits?.targets_hit) || 0 : 0;
  const shown = ext ? targets.length : 3;
  targets.slice(0, shown).forEach((t, i) => {
    const n = i + 1;
    if (!isNum(t)) return;
    if (ext && n >= ext.from && n < reachedN) return;
    rungs.push(ext && n >= ext.from
      ? {key: `t${n}`, label: `Target ${n} · extended`, price: Number(t), kind: 'target', extended: true, note: `${ext.label} · if reached`}
      : {key: `t${n}`, label: `Target ${n}`, price: Number(t), kind: 'target', note: 'if reached'});
  });
  if (open && isNum(p.ltp)) rungs.push({key: 'now', label: 'Now', price: Number(p.ltp), kind: 'now', note: 'open now'});
  if (!open && isNum(p.exit_price)) rungs.push({key: 'exit', label: 'Exit', price: Number(p.exit_price), kind: 'now', note: 'you exited here'});
  if (entry != null) rungs.push({key: 'entry', label: 'Entry', price: entry, kind: 'entry', note: open ? 'your average price' : 'you entered here'});
  const cur = force ? n(force.stop) : null;
  if (cur != null) rungs.push({key: 'stop', label: 'Stop', price: cur, kind: 'stop', note: `in force · ${stopSourceWord(force.source)}`});
  if (cur != null && force.trail) rungs.push({key: 'trail', label: force.trail.word, price: force.trail.stop, kind: 'stop', note: 'not the stop in force'});
  if (entryStop.stop != null && entryStop.stop !== cur) rungs.push({key: 'stop0', label: 'Stop at entry', price: entryStop.stop, kind: 'stop', note: '−1 trade R here'});
  if (rungs.length < 3) return null;
  // owner 5 Nov 2026 (T1 576.65 listed as a target to come under a stop in force of 594.30, after T1, T2 and the trail
  // stop were all recorded): a level the trade already reached says so, with its time and the price that traded
  // (the Tracker's level_hits, from the events); and each premium level's underlying level (underlying_at, modelled)
  const hits = open ? p.level_hits || {} : {};
  const hitWords = h => `hit ${istRecentTime(h.at, now)}${isNum(h.traded) ? ` (traded ${fixed(h.traded)})` : ''}`;
  rungs.forEach(r => {
    const t = r.kind === 'target' ? (hits.targets || []).find(h => `t${h.n}` === r.key) : null;
    const s = r.key === 'stop' && hits.stop && (!isNum(hits.stop.level) || Math.abs(Number(hits.stop.level) - r.price) < 1e-6) ? hits.stop : null;
    const h = t || s;
    if (h) Object.assign(r, {hit: hitWords(h), note: `${r.note.replace('if reached', 'reached')} · ${hitWords(h)}`});
    // owner 5 Nov 2026 13:05 (NIFTY NOV 23450 CE: T3 681.15 shown as to come at 1,128.70, a day after the trailing stop
    // hit): a target the price passed after the recorded stop hit is said so; the rule's plan ended at the stop
    else if (r.kind === 'target' && hits.stop && isNum(p.ltp) && sign * (Number(p.ltp) - r.price) >= 0) {
      Object.assign(r, {hit: 'passed after the stop hit', note: "passed after the stop was hit (the rule's plan ended at the stop)"});
    }
    const under = (p.underlying_at?.levels || []).find(u => Math.abs(Number(u.premium) - r.price) < 0.005);
    if (under) r.underlyingAt = Number(under.underlying);
  });
  rungs.sort((a, b) => b.price - a.price);
  const priced = rungs.map(r => {
    const rupees = r.kind === 'entry' ? null : fromEntry(r.price);
    const lotRs = r.kind === 'entry' ? null : perLot(r.price);
    return {...r, value: fixed(r.price), rupees: rupees == null ? null : exactMoney(rupees, {sign: true}), perLot: lotRs == null ? null : exactMoney(lotRs, {sign: true}), rupeesN: rupees, perLotN: lotRs, tone: tone(rupees)};
  });
  // the slots the rule did not fill sit beyond the targets it did (above them for a buy, below them for a sell, where
  // targets are lower prices), so the order of the rungs never changes
  const sell = sign < 0;
  const missing = (sell ? [1, 2, 3] : [3, 2, 1]).filter(i => !isNum(targets[i - 1])).map(i => ({key: `t${i}`, label: `Target ${i}`, kind: 'target', missing: true,
    value: DASH, rupees: null, note: lvOk ? `the rule set no T${i}` : lvWhy}));
  const inv = n(lv?.underlying_invalidation);
  const und = p.underlying || 'underlying';
  // T-1537: its own unit (an index in points, a stock's spot price in ₹), shown in its own section of the ladder
  const unit = isIndexSymbol(p.underlying) ? 'index pts' : 'spot ₹';
  const invalid = {key: 'invalid', label: 'Invalidation', kind: 'invalid', missing: inv == null, value: inv != null ? fixed(inv) : DASH, rupees: null, unit, underlying: und,
    note: inv != null ? `${und} spot, not premium` : lvOk ? 'the rule levels carry no invalidation' : lvWhy};
  return sell ? [...priced, ...missing, invalid] : [...missing, ...priced, invalid];
}

/** One line per word the file uses, in beginner wording (shown under the key figures). */
export function termsFor(p = {}, {open} = {}) {
  const out = [
    ['Trade R', '1 trade R = the loss you planned if the stop at entry is hit. +2 trade R = a profit twice that size.'],
    ['Stop at entry', 'The stop you had when you entered. Trade R is always measured from it, even after you move the stop.'],
  ];
  if (open) out.push(['Risk at the stop', 'The rupees you lose if the price reaches the current stop, charges and slippage included.']);
  else {
    out.push(['Charges', 'Brokerage, STT, exchange fees, stamp duty and GST. Net = gross − charges.']);
    out.push(['MAE / MFE', 'How far the trade went against you at its worst (MAE) and in your favour at its best (MFE).']);
  }
  return out;
}

/** Step 7 rule tally in words: "You kept 3 rules and broke 1; 2 could not be checked." */
export function ruleTally(checks = []) {
  const kept = checks.filter(c => c.status === 'KEPT').length, broken = checks.filter(c => c.status === 'BROKEN');
  const unchecked = checks.filter(c => c.status !== 'KEPT' && c.status !== 'BROKEN' && c.status !== 'N/A').length;
  const parts = [`You kept ${plural(kept, 'rule')}`];
  parts.push(broken.length ? `broke ${broken.length} (${broken.map(c => c.label.toLowerCase()).join(', ')})` : 'broke none');
  return `${parts.join(' and ')}${unchecked ? `; ${unchecked} could not be checked` : ''}.`;
}
