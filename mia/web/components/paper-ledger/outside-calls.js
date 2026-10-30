// T-2218 outside benchmark: the owner pastes a third-party option call; the server parses it (strict), saves it after
// the owner confirms, follows it on paper after the close and compares it with MarketMind's paper rows. The browser
// only shows the server's words and numbers (no maths here). OUTSIDE CALL everywhere: never a MarketMind idea, never a
// recommendation, never an order.
import {orchestratorBaseUrl} from '../../lib/backend-transport';
import {fmtPrice, fmtRupees} from '../../lib/personal-trades.js';
import rFormat from '../../lib/r-format.js';
import {istStamp} from '../../lib/ist-format.js';
import {cellView} from './model.js';

export const OUTSIDE_LABEL = 'OUTSIDE CALL · PAPER / SIMULATED';
const PATH = '/api/orchestrator/outside-calls';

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

export const fetchOutsideCalls = (fetcher = fetch, weeks = 4) => send(fetcher, `${PATH}?weeks=${Number(weeks) || 4}`, {method: 'GET'});
const post = (fetcher, path, body) => send(fetcher, path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
export const checkCall = (fetcher, form) => post(fetcher, `${PATH}/parse`, callBody(form));
export const saveCall = (fetcher, form) => post(fetcher, PATH, {...callBody(form), confirm: true});

/** The request body from the form: the pasted text, where it came from, and the call time (blank = now). */
export function callBody(form = {}) {
  const body = {text: String(form.text || ''), source: String(form.source || '').trim()};
  if (String(form.time || '').trim()) body.called_at = String(form.time).trim();
  return body;
}

/** The check result in plain words: what will be saved, or why it cannot be. */
export function checkView(result) {
  if (!result) return null;
  if (result.ok) return {ok: true, lines: [result.summary, `From ${result.source} at ${istStamp(result.called_at) || 'now'}`]};
  return {ok: false, lines: (result.reasons || []).map(r => `Not saved: ${r}`)};
}

/** One pasted call as a card: what was called, what happened on paper, and MarketMind's own ideas on that contract. */
export function callCard(item) {
  const r = item.result || null;
  const lines = [['Source', item.source], ['Called', istStamp(item.called_at) || item.session]];
  if (!r) {
    lines.push(['Result', item.waiting || 'Not followed yet']);
  } else {
    lines.push(['Result', OUTCOME_WORDS[r.outcome] || r.outcome]);
    if (r.entry_fill != null) lines.push(['Bought (paper)', `${fmtPrice(r.entry_fill)} at ${istStamp(r.entry_at) || 'time unknown'} (${FILL_WORDS[r.entry_fill_basis] || r.entry_fill_basis})`]);
    if (r.exit_fill != null) lines.push(['Sold (paper)', `${fmtPrice(r.exit_fill)} at ${istStamp(r.exit_at) || 'time unknown'} (${FILL_WORDS[r.exit_fill_basis] || r.exit_fill_basis})`]);
    if (r.net_rupees_1_lot != null) lines.push(['After costs, 1 lot', `${fmtRupees(r.net_rupees_1_lot)} (${rFormat.rText(r.net_r)})`]);
    else if (r.status === 'CLOSED' && r.cost_basis && r.cost_basis !== 'NOT_MODELLED') lines.push(['After costs, 1 lot', `not priced (${r.cost_basis.toLowerCase().replaceAll('_', ' ')})`]);
    if (r.outcome === 'T1_BEFORE_STOP' && r.targets_reached > 1) lines.push(['Later targets', `${r.targets_reached} targets reached before the stop (only target 1 is counted)`]);
    if (r.note) lines.push(['Note', r.note]);
  }
  const ours = item.marketmind_same_contract || [];
  lines.push(['MarketMind on this contract', ours.length
    ? ours.map(m => `${m.track === 'HELD' ? 'held idea' : 'idea'} ${OUTCOME_WORDS[m.outcome] ? OUTCOME_WORDS[m.outcome].toLowerCase() : m.outcome}${m.net_rupees_1_lot != null ? `, ${fmtRupees(m.net_rupees_1_lot)}` : ''}`).join(' · ')
    : 'no MarketMind paper idea on this contract']);
  const tone = r?.net_rupees_1_lot == null || r.net_rupees_1_lot === 0 ? undefined : r.net_rupees_1_lot > 0 ? 'good' : 'bad';
  return {id: item.call_id, title: item.summary, raw: item.raw_text, lines, tone};
}

/** One side of the comparison (a source, MarketMind's ideas, or its held ideas) in plain words. */
export function sideView(name, side) {
  if (!side) return {name, lines: ['No paper rows yet']};
  const score = side.score ? cellView(side.score) : null;
  const lines = [
    `${side.calls} ${side.calls === 1 ? 'call' : 'calls'}, ${side.entered} entered${side.not_entered ? `, ${side.not_entered} never reached the entry` : ''}${side.open ? `, ${side.open} still open` : ''}`,
    `Target 1 first: ${side.t1_first} · stop first: ${side.stop_first}${side.expired ? ` · open at expiry: ${side.expired}` : ''}`,
    `After costs, 1 lot each: ${side.net_rupees_1_lot_total == null ? 'nothing priced yet' : fmtRupees(side.net_rupees_1_lot_total)}`,
  ];
  if (score) lines.push(score.result, ...(score.expectancy ? [`Average ${score.expectancy}`] : []));
  return {name, lines};
}

export function compareView(data) {
  if (!data || data.status !== 'OK') return null;
  const sides = (data.sources || []).map(s => sideView(`Outside: ${s.source}`, s));
  const mm = data.marketmind || {};
  sides.push(sideView('MarketMind ideas (paper)', mm.live), sideView('MarketMind held ideas (paper)', mm.held));
  return {since: data.since, weeks: data.weeks, sides, cards: (data.calls || []).map(callCard), note: data.note};
}
