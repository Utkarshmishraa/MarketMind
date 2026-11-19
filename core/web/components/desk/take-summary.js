// Owner 12 Nov 2026 ("make sure the user wins money"): the selected idea's "Take this?" summary at the top of the Desk's
// case column: one answer (Ready / Not yet / Paper only), then entry zone, stop and T1 with the money per lot, R:R, how
// many lots today's room allows, the risk to the stop and the charges for one lot, one line why, and the regime and
// scenario the idea was judged in. Every figure is served: the row (core/ideas/desk_view.py idea_row and its
// `setting`), the idea's case read (core/ideas/idea_detail.py: the Decision verdict and notes, the Trade levels rows) and
// the Size card's view (lib/desk-logic/size-view.js sizeView). This file only picks and orders them. It states limits
// only and never suggests a size; nothing here approves, sizes or orders anything. Pure: no DOM, fetch or clock.
// T-3590: your own record on the row's idea type, from the trades service's results part (by_type, core/trades/
// view_results.py) joined on the row's served `family`: the same trades, won and net the Trades page's row says.
import {familyName} from '@/components/backtesting/model.js';
import {amount} from '@/components/trades/trades-words';

export const NO_RECORD = 'No trades of yours on this type yet';

const daysOf = part => {
  const from = Date.parse(part?.row?.from), to = Date.parse(part?.row?.to);
  return Number.isFinite(from) && Number.isFinite(to) && to >= from ? Math.round((to - from) / 86_400_000) : null;
};

/** One account's line: "Your record on 44 EMA pullback: 12 trades, 7 won, net +₹8,400 (last 30 days)". */
function oneRecord(family, part, prefix = '') {
  const r = (Array.isArray(part?.by_type) ? part.by_type : []).find(t => t && t.kind === 'IDEA' && t.family === family);
  if (!r || !r.trades) return `${prefix}${NO_RECORD}`;
  const days = daysOf(part);
  const net = typeof r.net === 'number' && Number.isFinite(r.net) ? `net ${amount(r.net)}` : 'net not known yet';
  return `${prefix}Your record on ${familyName(family)}: ${r.trades} trades, ${r.won ?? 0} won, ${net}`
    + (days ? ` (last ${days} days)` : '');
}

/** The record lines of `family` in the served results part (null: not read, or not readable -> no line). An unknown
 *  family or no matched trade -> NO_RECORD. Both accounts: one named line each (never one mixed figure). */
export function recordLines(family, results) {
  if (!results || results.state !== 'ok') return [];
  if (!family) return [NO_RECORD];
  if (Array.isArray(results.accounts)) {
    return results.accounts.map(b => oneRecord(family, b, b.account?.label ? `${b.account.label}: ` : ''));
  }
  return [oneRecord(family, results)];
}

const num = (row, name) => (Array.isArray(row?.numbers) ? row.numbers.find(n => n && n.name === name)?.value ?? null : null);
const card = (idea, id) => (Array.isArray(idea?.cards) ? idea.cards.find(c => c && c.id === id) || null : null);
const levelRow = (idea, key) => (card(idea, 'levels')?.rows || []).find(r => r && r.key === key) || null;
const sizeRow = (size, key) => (Array.isArray(size?.rows) ? size.rows.find(r => r && r.key === key) || null : null);
const withSub = (value, sub) => (value ? (sub ? `${value} (${sub})` : value) : null);

/** The answer to "Take this?" from the served status word: {word, tone}. */
export function takeAnswer(row) {
  if (row?.status === 'Ready') return {word: 'Ready: your call', tone: 'ok'};
  if (row?.status === 'Paper') return {word: 'Paper only: do not take', tone: 'info'};
  return {word: 'Not yet', tone: 'act'};
}

/** "NIFTY uptrend · Opening range retest · Experimental" from the row's served setting; '' when none. */
export function settingLine(row) {
  const s = row?.setting && typeof row.setting === 'object' ? row.setting : null;
  return s ? [s.regime, s.scenario, s.maturity].filter(Boolean).join(' · ') : '';
}

/** MM-MVP-028: what the alert was judged on, from the served setting's trace: "Judged on its quote of 09:42"; '' when
 *  none. T-3812 reopened (live 19 Nov 2026: a sent idea read 'Used options lane baseline regime router · settings
 *  a68c44b8b1f9'): the rule set's internal name and settings fingerprint are not words for the card; they stay in the
 *  served row (`setting.strategy_id`, `setting.config_hash`) and the alert's own audit record. */
export function traceLine(row) {
  const s = row?.setting && typeof row.setting === 'object' ? row.setting : null;
  return s?.quote_at ? `Judged on its quote of ${s.quote_at}` : '';
}

/**
 * row: the Desk row; idea: the case read's idea (null while it loads); size: sizeView's {rows} (null when the idea has
 * no sizing). -> {answer, facts: [{key, label, value, tone}], why, warn, setting, trace, experimental}
 */
export function takeSummary({row, idea = null, size = null, results = null}) {
  const decision = card(idea, 'decision');
  const entry = num(row, 'Entry'), now = num(row, 'Now');
  const stop = levelRow(idea, 'stop'), t1 = levelRow(idea, 't1');
  const facts = [
    {key: 'entry', label: 'Entry zone', value: entry ? (now ? `${entry} · now ${now}` : entry) : null},
    {key: 'stop', label: 'Stop', value: withSub(stop?.value || num(row, 'Stop'), stop?.sub), tone: 'act'},
    {key: 't1', label: 'T1', value: withSub(t1?.value || num(row, 'T1'), t1?.sub)},
    {key: 'rr', label: 'R:R', value: num(row, 'R:R')},
    // T-3923: a stock is sized in shares (sizeView's unit), never lots
    {key: 'room', label: `${size?.unit === 'share' ? 'Shares' : 'Lots'} your room allows`, value: sizeRow(size, 'room')?.value || null, tone: sizeRow(size, 'room')?.tone || ''},
    {key: 'risk', label: 'Risk to stop', value: sizeRow(size, 'risk')?.value || null},
    {key: 'cost', label: 'Charges', value: sizeRow(size, 'charges')?.value || null},
  ].filter(f => f.value);
  const chase = (decision?.notes || []).find(n => n && n.tone === 'act')?.text || '';
  const setting = settingLine(row);
  // T-3842 reopened (live 19 Nov 2026: 'signal gone ...' was served and nowhere on the page): a sent idea that can no
  // longer be taken (the row's `running` part) says the row's own reason, the one the list and the alert carry
  const why = row?.part === 'running' && row?.why ? row.why : decision?.verdict?.text || row?.why || '';
  return {answer: takeAnswer(row), facts, why, warn: chase, setting,
    trace: traceLine(row), experimental: Boolean(row?.setting?.maturity), record: recordLines(row?.family || null, results),
    news: newsFlowLines(row)};
}

/** T-4119: what the stock's own news flow and recent company facts say, as the server worded them (row.news_sentiment:
 *  "News on this name: 4 stories in 3 days ...", results out, block deal; the first line is "Against the news flow" only
 *  when the flow is strong, recent and a measured edge the other way). Information only; [] when none was stored. */
export function newsFlowLines(row) {
  const lines = row?.news_sentiment && Array.isArray(row.news_sentiment.lines) ? row.news_sentiment.lines : [];
  return lines.filter(l => typeof l === 'string' && l.trim()).slice(0, 6);
}

/** Every word the summary draws (the screen-words test). */
export function takeStrings(summary) {
  return [summary.answer.word, ...summary.facts.flatMap(f => [f.label, f.value]), summary.why, summary.warn, summary.setting, summary.trace, ...(summary.record || []), ...(summary.news || [])].filter(Boolean);
}
