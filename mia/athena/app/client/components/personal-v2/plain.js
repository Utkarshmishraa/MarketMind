// 9 Oct 2026 (user: "numbers floating everywhere; the user is an inexperienced trader"): the plain-language layer of the
// trade file. Pure functions over the same Tracker payload TradeFile already renders: ONE sentence a beginner can read,
// a small set of key figures (label · value · short basis), a price ladder and one-line meanings of the words used.
// Nothing new is computed that the file did not already show; unknown stays UNKNOWN with its reason, never zero.
import {DASH, displayNameOf, fmtInt, fmtPct, fmtPrice, fmtRupees, isNum} from '@/lib/personal-trades';
import {entryStopOf, fmtAcctR, fmtTradeR, istHM, stopSourceWord, UNKNOWN} from './model';

const n = v => (isNum(v) ? Number(v) : null);
const abs = v => fmtRupees(Math.abs(Number(v)), {signed: false});
const rs = v => `₹${fmtPrice(v)}`;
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
  const money = isNum(p.net_pnl) ? pnlWords(p.net_pnl, 'after charges') : pnlWords(p.gross_pnl, 'before charges');
  const r = isNum(p.r_net) ? fmtTradeR(p.r_net) : isNum(p.r_gross) ? `${fmtTradeR(p.r_gross)} before charges` : `trade R ${UNKNOWN}: no stop recorded at entry`;
  return `${did} — ${money} (${isNum(p.net_pnl) ? '' : `charges ${UNKNOWN}; `}${r}).`;
}

/** One sentence for an open trade: what you hold, the price now and the open P&L (gross: charges come at the exit). */
export function openSentence(p = {}, {stale, lastSync} = {}) {
  const sell = sideOf(p) === 'SELL';
  const did = `You ${sell ? 'sold' : 'bought'} ${sizeWords(p)} of ${displayNameOf(p)} at ${isNum(p.avg_price) ? rs(p.avg_price) : `a price ${UNKNOWN}`} (average).`;
  const pnl = isNum(p.unrealised) ? p.unrealised : p.pnl;
  const now = !isNum(p.ltp) ? `The price now is ${UNKNOWN}.`
    : `${stale ? `It was ${rs(p.ltp)} at ${istHM(lastSync) || DASH} (STALE)` : `It is now ${rs(p.ltp)}`} — open ${pnlWords(pnl, 'before charges')}${isNum(p.risk_now?.r_multiple_now) ? ` (${fmtTradeR(p.risk_now.r_multiple_now)})` : ''}.`;
  return `${did} ${now}`;
}

/** "If the price falls to the stop …, you lose about …" from the Tracker's risk at the current stop (charges included). */
export function riskSentence(p = {}) {
  const r = p.risk_now || {};
  const move = sideOf(p) === 'SELL' ? 'rises' : 'falls';
  if (!isNum(r.stop)) return {text: 'No stop is set, so the possible loss cannot be measured and no stop alert can fire.', unknown: true};
  const where = `If the price ${move} to ${stopSourceWord(r.stop_source)} ${rs(r.stop)}`;
  if (!isNum(r.risk_at_stop)) return {text: `${where}, the loss is ${UNKNOWN}${r.reason ? ` (${r.reason})` : ''}.`, unknown: true};
  if (Number(r.risk_at_stop) <= 0) return {text: `${where}, the Tracker measures no loss from your entry (risk at the stop ${fmtRupees(0, {signed: false})}).`, unknown: false};
  const inR = isNum(r.risk_at_stop_r) ? ` = ${fmtAcctR(r.risk_at_stop_r)}` : '';
  return {text: `${where}, you lose about ${abs(r.risk_at_stop)} including charges${inR}.`, unknown: false};
}

const card = (key, label, value, sub, t, unknown) => ({key, label, value, sub, tone: t, unknown: Boolean(unknown)});

/** The key figures of the trade, in a fixed order: Entry · Now/Exit · Stop · Target · P&L · trade R. */
export function keyCards(p = {}, {open, stale, lastSync} = {}) {
  const entryStop = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  if (open) {
    const t = Array.isArray(p.levels?.targets) ? p.levels.targets : [];
    const pnl = isNum(p.unrealised) ? p.unrealised : p.pnl;
    const stop = p.risk_now?.stop;
    const moved = isNum(stop) && entryStop.stop != null && Number(stop) !== entryStop.stop;
    return [
      card('entry', 'Entry ₹', isNum(p.avg_price) ? fmtPrice(p.avg_price) : UNKNOWN, 'your average price', undefined, !isNum(p.avg_price)),
      card('now', 'Now ₹', isNum(p.ltp) ? fmtPrice(p.ltp) : UNKNOWN, stale ? `STALE · as of ${istHM(lastSync) || DASH}` : lastSync ? `Kite · ${istHM(lastSync)}` : 'Kite price', stale ? 'act' : undefined, !isNum(p.ltp)),
      card('stop', 'Stop ₹', isNum(stop) ? fmtPrice(stop) : UNKNOWN, isNum(stop) ? `${stopSourceWord(p.risk_now.stop_source)}${moved ? ` · at entry ${fmtPrice(entryStop.stop)}` : ''}` : 'no stop set', isNum(stop) ? undefined : 'act', !isNum(stop)),
      card('target', 'Target ₹', t[0] != null ? fmtPrice(t[0]) : DASH, t[0] != null ? `T1 (MIA rule)${t[1] != null ? ` · T2 ${fmtPrice(t[1])}` : ''}` : 'no MIA rule target'),
      card('pnl', 'P&L now', isNum(pnl) ? fmtRupees(pnl) : UNKNOWN, `before charges${isNum(p.pnl_pct) ? ` · ${fmtPct(p.pnl_pct)}` : ''}`, stale ? undefined : tone(pnl), !isNum(pnl)),
      card('r', 'Trade R now', isNum(p.risk_now?.r_multiple_now) ? fmtTradeR(p.risk_now.r_multiple_now).replace(' trade R', '') : UNKNOWN, isNum(p.risk_now?.r_multiple_now) ? 'from the stop at entry' : 'no stop recorded at entry', undefined, !isNum(p.risk_now?.r_multiple_now)),
    ];
  }
  const lv = p.levels_at_entry || {};
  const t = Array.isArray(lv.targets) ? lv.targets : [];
  const net = isNum(p.net_pnl);
  return [
    card('entry', 'Entry ₹', isNum(p.entry_price) ? fmtPrice(p.entry_price) : UNKNOWN, `${sideOf(p) === 'SELL' ? 'sold' : 'bought'}${istHM(p.entry_at) ? ` at ${istHM(p.entry_at)}` : ''}`, undefined, !isNum(p.entry_price)),
    card('exit', 'Exit ₹', isNum(p.exit_price) ? fmtPrice(p.exit_price) : UNKNOWN, `${sideOf(p) === 'SELL' ? 'bought back' : 'sold'}${istHM(p.exit_at) ? ` at ${istHM(p.exit_at)}` : ''}`, undefined, !isNum(p.exit_price)),
    card('stop', 'Stop at entry ₹', entryStop.stop != null ? fmtPrice(entryStop.stop) : UNKNOWN, entryStop.stop != null ? stopSourceWord(entryStop.source) : 'none recorded', entryStop.stop != null ? undefined : 'act', entryStop.stop == null),
    card('target', 'Target ₹', t[0] != null ? fmtPrice(t[0]) : DASH, t[0] != null ? `T1 (MIA rule)${t[1] != null ? ` · T2 ${fmtPrice(t[1])}` : ''}` : 'no MIA rule target recorded'),
    card('pnl', 'P&L', net ? fmtRupees(p.net_pnl) : isNum(p.gross_pnl) ? fmtRupees(p.gross_pnl) : UNKNOWN, net ? `after ${fmtRupees(p.costs?.total, {signed: false})} charges` : `before charges · charges ${UNKNOWN}`, tone(net ? p.net_pnl : p.gross_pnl), !net && !isNum(p.gross_pnl)),
    card('r', 'Trade R', isNum(p.r_net) ? fmtTradeR(p.r_net).replace(' trade R', '') : UNKNOWN, isNum(p.r_net) ? 'after charges' : 'no stop recorded at entry', tone(p.r_net), !isNum(p.r_net)),
  ];
}

/**
 * The price ladder, highest first: targets, now/exit, entry, stop(s). Each rung says what it means for the whole position
 * in ₹ from the entry (gross, before charges). Returned only when at least three prices are known.
 */
export function priceLadder(p = {}, {open} = {}) {
  const entry = n(open ? p.avg_price : p.entry_price);
  const qty = n(p.quantity) == null ? null : Math.abs(n(p.quantity));
  const sign = sideOf(p) === 'SELL' ? -1 : 1;
  const fromEntry = v => (entry == null || qty == null || !isNum(v) ? null : sign * (Number(v) - entry) * qty);
  const entryStop = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const targets = (open ? p.levels?.targets : p.levels_at_entry?.targets) || [];
  const rungs = [];
  targets.slice(0, 2).forEach((t, i) => { if (isNum(t)) rungs.push({key: `t${i + 1}`, label: `Target ${i + 1}`, price: Number(t), kind: 'target', note: 'if reached'}); });
  if (open && isNum(p.ltp)) rungs.push({key: 'now', label: 'Now', price: Number(p.ltp), kind: 'now', note: 'open now'});
  if (!open && isNum(p.exit_price)) rungs.push({key: 'exit', label: 'Exit', price: Number(p.exit_price), kind: 'now', note: 'you exited here'});
  if (entry != null) rungs.push({key: 'entry', label: 'Entry', price: entry, kind: 'entry', note: open ? 'your average price' : 'you entered here'});
  const cur = open ? n(p.risk_now?.stop) : null;
  if (cur != null) rungs.push({key: 'stop', label: 'Stop', price: cur, kind: 'stop', note: stopSourceWord(p.risk_now?.stop_source)});
  if (entryStop.stop != null && entryStop.stop !== cur) rungs.push({key: 'stop0', label: 'Stop at entry', price: entryStop.stop, kind: 'stop', note: '−1 trade R here'});
  if (rungs.length < 3) return null;
  rungs.sort((a, b) => b.price - a.price);
  const hi = rungs[0].price, lo = rungs[rungs.length - 1].price;
  return rungs.map(r => {
    const rupees = r.kind === 'entry' ? null : fromEntry(r.price);
    return {...r, value: fmtPrice(r.price), rupees: rupees == null ? null : fmtRupees(rupees), tone: tone(rupees), pos: hi === lo ? 50 : Math.round((r.price - lo) / (hi - lo) * 100)};
  });
}

/** One line per word the file uses, in beginner wording (shown under the key figures). */
export function termsFor(p = {}, {open, oneR} = {}) {
  const out = [
    ['Trade R', '1 trade R = the loss you planned if the stop at entry is hit. +2 trade R = a profit twice that size.'],
    ['Stop at entry', 'The stop you had when you entered. Trade R is always measured from it, even after you move the stop.'],
  ];
  if (open) out.push(['R (acct)', `Rupees divided by your 1R, the planned risk per trade${isNum(oneR) ? ` (${fmtRupees(oneR, {signed: false})} today)` : ''}.`]);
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
  return `${parts.join(' and ')}${unchecked ? `; ${unchecked} could not be checked (UNAVAILABLE)` : ''}.`;
}
