// T-2218 outside benchmark: the owner pastes a third-party option call; the server parses it (strict), saves it after
// the owner confirms, follows it on paper after the close and compares it with MarketMind's paper rows. The browser
// only shows the server's words and numbers (no maths here). OUTSIDE CALL everywhere: never a MarketMind idea, never a
// recommendation, never an order.
import {orchestratorBaseUrl} from '../../lib/backend-transport';
import {exactMoney, fixed} from '../../lib/ui-core/money.js';
import rFormat from '../../lib/r-format.js';
import {istStamp} from '../../lib/ist-format.js';
import {cellView} from './model.js';

import {provenanceLabel} from '../../lib/ui-core/provenance.js';

// T-2642 Part 8: an outside call followed on paper over live quotes (the one vocabulary)
export const OUTSIDE_PROVENANCE = provenanceLabel('OUTSIDE CALL / PAPER / SIMULATED', 'paper');
export const OUTSIDE_LABEL = `OUTSIDE CALL · ${OUTSIDE_PROVENANCE}`;
export const DEFAULT_OUTSIDE_SOURCE = 'Liquide';
const PATH = '/api/ideas/outside-calls';

/** Blank or whitespace-only source uses the same default in the Desk and Paper forms. */
export const outsideCallSource = form => String(form?.source || '').trim() || DEFAULT_OUTSIDE_SOURCE;

export const OUTCOME_WORDS = {
  OPEN: 'Still open',
  NOT_ENTERED: 'Entry price never reached',
  T1_BEFORE_STOP: 'Target 1 reached before the stop',
  STOP_FIRST: 'Stop hit first',
  EXPIRED: 'Still open at expiry (closed at the last price)',
  NO_DATA: 'No market data for this contract',
};
const FILL_WORDS = {TAPE: 'recorded quote', CANDLE: 'minute bar price'};

async function send(fetcher, path, init) {
  const response = await fetcher(`${orchestratorBaseUrl()}${path}`, {cache: 'no-store', ...init});
  let data = {};
  try { data = await response.json(); } catch { /* empty body */ }
  if (!response.ok) {
    const detail = data.detail;
    const reasons = Array.isArray(detail?.reasons) ? detail.reasons : null;
    const error = new Error(reasons ? reasons.join('; ') : typeof detail === 'string' ? detail : `HTTP ${response.status}`);
    error.reasons = reasons;
    throw error;
  }
  return data;
}

/** ``months`` (T-2433): calendar months to compare per month; the server then also sends the per-month blocks. */
export const fetchOutsideCalls = (fetcher = fetch, weeks = 4, months = 0) =>
  send(fetcher, `${PATH}?weeks=${Number(weeks) || 4}${Number(months) > 0 ? `&months=${Number(months)}` : ''}`, {method: 'GET'});
const post = (fetcher, path, body) => send(fetcher, path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
export const checkCall = (fetcher, form) => post(fetcher, `${PATH}/parse`, callBody(form));
export const saveCall = (fetcher, form) => post(fetcher, PATH, {...callBody(form), confirm: true});

/** The request body from the form: the pasted text, where it came from, and the call time (blank = now). T-2435: or the
 * searched contract (instrument_token) with its optional levels, and the state it is added in (WATCHING / BOUGHT). */
export function callBody(form = {}) {
  const body = form.contract ? {instrument_token: form.contract.instrument_token, levels: levelsBody(form)}
    : {text: String(form.text || '')};
  body.source = outsideCallSource(form);
  if (form.state) body.state = form.state;
  if (String(form.time || '').trim()) body.called_at = String(form.time).trim();
  return body;
}

const blank = v => String(v ?? '').trim();
/** T-2435: the form's optional levels as the server reads them (blank = not given; the server checks the numbers). */
export function levelsBody(form = {}) {
  const kind = form.entryKind || 'ABOVE';
  const out = {entry_kind: kind};
  if (kind === 'RANGE') {
    if (blank(form.entryLow)) out.entry_low = blank(form.entryLow);
    if (blank(form.entryHigh)) out.entry_high = blank(form.entryHigh);
  } else if (blank(form.entry)) out.entry = blank(form.entry);
  if (blank(form.stop)) out.stop = blank(form.stop);
  const targets = blank(form.targets).split(/[\s,/]+/).filter(Boolean);
  if (targets.length) out.targets = targets;
  if (blank(form.lot)) out.lot = blank(form.lot);
  return out;
}

// T-2435: search the instrument list the server holds (no Kite call per keystroke; Research page) and the open calls (News)
export const searchContracts = (fetcher, q) => send(fetcher, `${PATH}/search?q=${encodeURIComponent(String(q || '').slice(0, 80))}`, {method: 'GET'});
export const fetchWatchlist = (fetcher = fetch) => send(fetcher, `${PATH}/watchlist`, {method: 'GET'});

/** The check result in plain words: what will be saved, or why it cannot be. */
export function checkView(result) {
  if (!result) return null;
  if (result.ok) return {ok: true, lines: [result.summary, `From ${result.source} at ${istStamp(result.called_at) || 'now'}`,
    ...(result.paper ? [`Note: ${result.paper}`] : [])], ...(result.verdict ? {verdict: verdictView(result.verdict)} : {})};
  return {ok: false, lines: (result.reasons || []).map(r => `Not saved: ${r}`)};
}

/** T-2435: MarketMind's rule checks in plain words ({label, headline, tone, lines}); null when the server sent none. */
export function verdictView(verdict) {
  if (!verdict) return null;
  const mark = c => (c.ok === true ? 'ok' : c.ok === false ? 'no' : 'fact');
  return {label: verdict.label, headline: verdict.text, tone: verdict.passes ? 'good' : 'bad',
    lines: (verdict.checks || []).map(c => ({check: c.check, text: c.text, mark: mark(c)}))};
}

/** One pasted call as a card: what was called, what happened on paper, and MarketMind's own ideas on that contract. */
export function callCard(item) {
  const r = item.result || null;
  const lines = [['Source', item.source], ['Called', istStamp(item.called_at) || item.session]];
  // T-2425: a call pasted by mistake: kept in the history, labelled, left out of every score (server compare_view)
  if (item.withdrawn) lines.push(['Withdrawn', 'pasted by mistake: not followed and left out of every score']);
  if (!r) {
    lines.push(['Result', item.waiting || 'Not followed yet']);
  } else {
    lines.push(['Result', OUTCOME_WORDS[r.outcome] || r.outcome]);
    if (r.entry_fill != null) lines.push(['Bought (paper)', `${fixed(r.entry_fill)} at ${istStamp(r.entry_at) || 'time unknown'} (${FILL_WORDS[r.entry_fill_basis] || r.entry_fill_basis})`]);
    if (r.exit_fill != null) lines.push(['Sold (paper)', `${fixed(r.exit_fill)} at ${istStamp(r.exit_at) || 'time unknown'} (${FILL_WORDS[r.exit_fill_basis] || r.exit_fill_basis})`]);
    if (r.net_rupees_1_lot != null) lines.push(['After costs, 1 lot', `${exactMoney(r.net_rupees_1_lot, {sign: true})} (${rFormat.rText(r.net_r)})`]);
    else if (r.status === 'CLOSED' && r.cost_basis && r.cost_basis !== 'NOT_MODELLED') lines.push(['After costs, 1 lot', `not priced (${r.cost_basis.toLowerCase().replaceAll('_', ' ')})`]);
    if (r.outcome === 'T1_BEFORE_STOP' && r.targets_reached > 1) lines.push(['Later targets', `${r.targets_reached} targets reached before the stop (only target 1 is counted)`]);
    if (r.note) lines.push(['Note', r.note]);
  }
  const ours = item.marketmind_same_contract || [];
  lines.push(['MarketMind on this contract', ours.length
    ? ours.map(m => `${m.track === 'HELD' ? 'held idea' : 'idea'} ${OUTCOME_WORDS[m.outcome] ? OUTCOME_WORDS[m.outcome].toLowerCase() : m.outcome}${m.net_rupees_1_lot != null ? `, ${exactMoney(m.net_rupees_1_lot, {sign: true})}` : ''}`).join(' · ')
    : 'no MarketMind paper idea on this contract']);
  const tone = item.withdrawn || r?.net_rupees_1_lot == null || r.net_rupees_1_lot === 0 ? undefined : r.net_rupees_1_lot > 0 ? 'good' : 'bad';
  return {id: item.call_id, title: item.withdrawn ? `${item.summary} (withdrawn)` : item.summary, raw: item.raw_text, lines, tone,
    withdrawn: Boolean(item.withdrawn)};
}

/** One side of the comparison (a source, MarketMind's ideas, or its held ideas) in plain words. */
export function sideView(name, side) {
  if (!side) return {name, lines: ['No paper rows yet'], raw: null};
  const score = side.score ? cellView(side.score) : null;
  const lines = [
    `${side.calls} ${side.calls === 1 ? 'call' : 'calls'}, ${side.entered} entered${side.not_entered ? `, ${side.not_entered} never reached the entry` : ''}${side.open ? `, ${side.open} still open` : ''}`,
    `Target 1 first: ${side.t1_first} · stop first: ${side.stop_first}${side.expired ? ` · open at expiry: ${side.expired}` : ''}`,
    `After costs, 1 lot each: ${side.net_rupees_1_lot_total == null ? 'nothing priced yet' : exactMoney(side.net_rupees_1_lot_total, {sign: true})}`,
  ];
  if (score) lines.push(score.result, ...(score.expectancy ? [`Average ${score.expectancy}`] : []));
  return {name, lines, raw: side};   // T-2491: raw = the server's side, for the tile's figures
}

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const monthName = key => { const [y, m] = String(key).split('-').map(Number); return MONTH_NAMES[m - 1] ? `${MONTH_NAMES[m - 1]} ${y}` : String(key); };

/** T-2433: one source (or MarketMind) in one month in plain words. The hit rate is the server's words: below 30 decided
 * calls it says so instead of a rate. Withdrawn and watch-only calls are named, never scored. */
export function monthSideView(name, side, {outside = true} = {}) {
  if (!side) return {name, lines: ['No paper rows yet'], raw: null};
  const lines = [`${side.calls} ${side.calls === 1 ? 'call' : 'calls'} scored, ${side.entered} entered, ${side.t1_first + side.stop_first + side.expired} decided`,
    side.hit_rate_words,
    `After costs, 1 lot: ${side.net_rupees_1_lot_total == null ? 'nothing priced yet' : `${exactMoney(side.net_rupees_1_lot_total, {sign: true})} in total, ${exactMoney(side.net_rupees_1_lot_average, {sign: true})} per call`}`];
  if (outside) {
    if (side.watch_only) lines.push(`${side.watch_only} watch-only ${side.watch_only === 1 ? 'call' : 'calls'}: not scored (no entry, stop and target)`);
    if (side.withdrawn) lines.push(`${side.withdrawn} withdrawn ${side.withdrawn === 1 ? 'call' : 'calls'}: left out`);
    if (side.not_followed_yet) lines.push(`${side.not_followed_yet} not followed yet (after tonight's close)`);
    const o = side.overlap || {};
    lines.push(`MarketMind had an idea on the same contract for ${o.same_contract || 0} of these calls, on the same day for ${o.same_day || 0}`);
  }
  return {name, lines, raw: side};
}

/** The per-month blocks (newest first): each source next to MarketMind's own paper ideas of the same month. */
export function monthlyView(data) {
  if (!data || data.status !== 'OK' || !Array.isArray(data.monthly)) return null;
  return data.monthly.map(m => ({key: m.month, title: monthName(m.month), raw: m,
    sides: [...m.sources.map(s => monthSideView(`Outside: ${s.source}`, s)),
      monthSideView('MarketMind ideas (paper)', m.marketmind?.live, {outside: false}),
      monthSideView('MarketMind held ideas (paper)', m.marketmind?.held, {outside: false})]}));
}

export function compareView(data) {
  if (!data || data.status !== 'OK') return null;
  const sides = (data.sources || []).map(s => sideView(`Outside: ${s.source}`, s));
  const mm = data.marketmind || {};
  sides.push(sideView('MarketMind ideas (paper)', mm.live), sideView('MarketMind held ideas (paper)', mm.held));
  return {since: data.since, weeks: data.weeks, months: monthlyView(data), monthNote: data.month_note || null, sides, cards: (data.calls || []).map(callCard), note: data.note};
}
