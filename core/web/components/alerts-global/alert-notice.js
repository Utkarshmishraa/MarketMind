// T-4239 / T-3734 (owner 19 Nov 2026: "notify the owner off-screen like Liquide does with its ideas: clean, evidence-first
// messages, remove unwanted text"; "i dont want any bot": the owner's own browser is the delivery, nothing leaves the app).
// THE one place an alert is worded as a message. The Chrome notification (chrome-notify.js notificationText), the Alert box
// row's line (alert-box.js) and the spoken line (alert-voice.js spokenLine, called here) all read alertMessage(), so the
// three never say different things. Pure: no clock (the alert's own times come in on the effect), no network.
//
// An idea alert whose card carries the server's facts (core ideas/alerts/notice.py: e.notice) is five short lines, evidence
// first, a line left out when its facts do not exist, nothing invented:
//   NIFTY NOV 25300 CE · Bullish · Opening range breakout
//   Entry 120.00-124.05 · Stop 98.00 (trailed up from 90.00 at 10:42) · Targets 140.00 / 160.00
//   Signal 10:15 5-min close above 25,300 · alert 10:32 (17 min later) · +0.4 % since the signal
//   Our record for this setup: 31 alerts, 58 % reached target 1 (95 % range 41-74 %, measured, small sample)
//   Record: no edge yet (n 138)   (the backtest grade, left out without a record; the card has the full sentence)
// Any other alert is its words and its contract (the title) and no status filler. No boilerplate, no codes, no repeated name.
import fmtCore from '../../lib/desk-logic/fmt-core.js';
import {istClock} from '../../lib/ist-format.js';
import {eventWords, spokenLine} from './alert-voice';
import {effectContractName} from './surfaces';

const SEP = ' · ';
const DIRECTION = {1: 'Bullish', '-1': 'Bearish'};
const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const price = (v) => fmtCore.price(v);

/** "Entry 120.00-124.05 · Stop 98.00 (trailed up from 90.00 at 10:42) · Targets 140.00 / 160.00"; '' when it has no level. Pure. */
export function levelsLine(n) {
  if (!n) return '';
  const parts = [];
  if (num(n.entry) !== null) parts.push(`Entry ${price(n.entry)}${num(n.top) !== null ? `-${price(n.top)}` : ''}`);
  if (num(n.stop) !== null) parts.push(`Stop ${price(n.stop)}${n.stop_note ? ` (${n.stop_note})` : ''}`);
  if (Array.isArray(n.targets) && n.targets.length) parts.push(`Targets ${n.targets.filter((t) => num(t) !== null).map(price).join(' / ')}`);
  return parts.join(SEP);
}

/** "Signal 10:15 5-min close above 25,300 · alert 10:32 (17 min later) · +0.4 % since the signal"; '' with no time. `alertAt` = ms. Pure. */
export function whenLine(n, alertAt) {
  if (!n) return '';
  const signalAt = Date.parse(n.at || '');
  const parts = [];
  if (Number.isFinite(signalAt)) parts.push(`Signal ${istClock(signalAt)}${n.signal ? ` ${n.signal}` : ''}`);
  if (Number.isFinite(alertAt)) {
    const later = Number.isFinite(signalAt) && alertAt >= signalAt ? Math.floor((alertAt - signalAt) / 60000) : null;
    parts.push(`alert ${istClock(alertAt)}${later === null ? '' : later > 0 ? ` (${later} min later)` : ' (same minute)'}`);
  }
  if (num(n.since) !== null) parts.push(`${n.since >= 0 ? '+' : '-'}${Math.abs(n.since).toFixed(1)} % since the signal`);
  return parts.join(SEP);
}

/** "Our record for this setup: 31 alerts, 58 % reached target 1 (95 % range 41-74 %, measured, small sample)". Under the reporting
 *  minimum the count only, never a rate. Pure. */
export function recordLine(r) {
  const head = 'Our record for this setup: ';
  if (!r || r.state === 'none') return `${head}none yet`;
  const what = r.line === 'sent' ? 'alerts' : 'paper alerts';
  if (r.state === 'few') return `${head}not enough ${what} yet (${r.n} of ${r.min})`;
  const flags = [];
  if (num(r.low) !== null && num(r.high) !== null) flags.push(`95 % range ${r.low}-${r.high} %`);
  flags.push(r.modelled ? `${r.modelled} of ${r.n} on a modelled premium` : 'measured');
  if (r.small) flags.push('small sample');
  return `${head}${r.n} ${what}, ${r.pct} % reached target 1 (${flags.join(', ')})`;
}

/** "Record: no edge yet (n 138)": the backtest grade of the setup in one short line (the full sentence is on the Ideas card, core
 *  ideas/edge_record.py); '' without a grade. Research, never a promise. Pure. */
const EDGE_WORDS = {PROVEN: 'proven edge', 'small edge': 'small edge', 'no edge': 'no edge yet', 'not tested': 'not tested'};
export function edgeLine(e) {
  const words = e && typeof e === 'object' ? EDGE_WORDS[e.grade] : null;
  return words ? `Record: ${words} (n ${Number.isFinite(e.n) ? e.n : 0})` : '';
}

/** The headline of a takeable idea: "NIFTY NOV 25300 CE · Bullish · Opening range breakout". */
const headline = (e, n) => [effectContractName(e) || String(e.symbol || '').trim(), DIRECTION[n.dir], n.rule].filter(Boolean).join(SEP);

/**
 * The one message of an alert effect: {title, lines, body, line, spoken, evidence}.
 *   title     the Chrome notification's title: the headline of a verified idea with facts, else the event and its contract
 *   lines     the evidence lines under it (levels, when, record), [] when the alert has none
 *   body      lines joined for Chrome ("\n"), '' for an alert with none (its title says it all)
 *   line      the Alert box row's evidence (levels and when; the record stays on the row's own chips), '. ' joined
 *   spoken    the spoken line (alert-voice spokenLine)
 * `held` = your open positions' symbols (the spoken line names an expiry only when you hold two). Pure.
 */
export function alertMessage(e, held = []) {
  const n = e && e.notice && typeof e.notice === 'object' ? e.notice : null;
  const spoken = spokenLine(e, held);
  const name = effectContractName(e);
  if (e && e.everyEvent && e.verified && !e.lapsed && n) {
    const alertAt = e.firedAt ?? e.at;
    const levels = levelsLine(n), when = whenLine(n, alertAt), record = recordLine(n.record), edge = edgeLine(n.edge);
    const lines = [levels, when, record, edge].filter(Boolean);
    return {title: headline(e, n), lines, body: lines.join('\n'), line: [levels, when].filter(Boolean).join('. '), spoken};
  }
  return {title: name ? `${eventWords(e)}${SEP}${name}` : '', lines: [], body: '', line: '', spoken};
}
