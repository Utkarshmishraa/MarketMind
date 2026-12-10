// T-2449 (owner 30 Oct 2026, redesign 6/7), T-2507 (design 8.2): Options is ONE page per symbol. An option index shows the
// options tool (InsightScreen); below it, and for a stock, the research cards in the page's urgency order
// (core/config/ui/order.json "research"): our past ideas on the symbol and how they ended, and the "Ask about this" slot.
// The symbol's price is the header's (an index) or the chart's (a stock), its levels are Charts' and the Desk's, its news
// is the News page's: here they are links ("Open in Charts ›", "News on <symbol> ›"), never a second copy.
// Pure: no fetch, no React. Every figure comes from a read the app already makes:
// - the symbol list: Charts' stock list (DATASETS.stockList, the instrument list already loaded; no Kite call
//   per keystroke) and the option indices (components/chart/model INDICES);
// - past ideas: the Orchestrator's ideas list (newest first), with each idea's own status and realised legs.
// Decision support only: nothing here approves, sizes or orders anything.
import {INDICES, isIndexSymbol} from '@/components/chart/quick-contract';
import {stockChoices} from '@/components/chart/stock-search';
import {istDate} from '@/lib/ist-format';
import {signedNumber} from '@/lib/ui-core/money.js';
import {numberText} from '@/lib/ui-core/fact-format';
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import {orderedSections} from '@/lib/urgency';
import {RELAY} from './lib/api';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {indexEntry} from './lib/index-list';
import {indexEntry as oneIndex, indexName, optionExchange} from '@/lib/indices.js';

export const RESEARCH_PAGE = 'research';
export const DEFAULT_SYMBOL = 'NIFTY';
export const SECTION_TITLES = Object.freeze({ideas: label => `Past ideas on ${label}`, ask: 'Ask about this'});
export const ASK_SLOT_TEXT = 'Ask about this symbol: answers use only the facts shown, with their source.';
const IDEAS_SHOWN = 8;
const SYMBOL = /^[A-Z0-9&._-]{1,30}$/;

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const up = v => String(v ?? '').trim().toUpperCase().replace(/^(NSE|BSE):/, '');
const unavailable = (reason) => ({state: 'unavailable', reason});
const loading = (what) => ({state: 'loading', reason: `Loading ${what}…`});

/** The chosen symbol in one shape; null for an unreadable value. `indices`: the shared index list (lib/index-list.js,
 *  owner 16 Nov 2026); while it is unread the Charts index names stand in. `recorded`: an index with a recorded chain. */
export function researchSymbol(raw, indices = null) {
  const symbol = up(raw);
  if (!SYMBOL.test(symbol)) return null;
  const listed = indexEntry(indices, symbol);
  const index = INDICES.find(i => i.symbol === symbol);
  const kind = listed || isIndexSymbol(symbol) ? 'index' : 'stock';
  // T-3661: an index's exchange comes from the one index list (lib/indices.js): SENSEX / BANKEX are BSE with options on
  // BFO, never the NSE default a stock gets
  const known = kind === 'index' ? oneIndex(symbol) : null;
  const exchange = listed?.exchange || known?.exchange || 'NSE';
  return {symbol, kind, label: kind === 'index' ? indexName(symbol, index?.label || listed?.label || symbol) : symbol, exchange,
    optionExchange: kind === 'index' ? optionExchange({exchange}) : null,
    recorded: kind === 'index' ? (listed ? listed.recorded : true) : false};
}

/** The page URL of a symbol. An index also carries ?index= (the Options tool and old links follow it). */
export function researchHref(symbol, indices = null) {
  const subject = researchSymbol(symbol, indices) || researchSymbol(DEFAULT_SYMBOL);
  const q = new URLSearchParams({symbol: subject.symbol});
  if (subject.kind === 'index') q.set('index', subject.symbol);
  return `/option-chain?${q.toString()}`;
}

/** The symbol of a URL: ?symbol=, else the old ?index= (old option deep links ?q=, ?strike=, ?view=pvo still reach the
 *  Options tool, which reads them itself). */
export function researchFromParams(params = {}) {
  const get = k => (params && typeof params.get === 'function' ? params.get(k) : params?.[k]) || '';
  const subject = researchSymbol(get('symbol') || get('index') || DEFAULT_SYMBOL) || researchSymbol(DEFAULT_SYMBOL);
  return {symbol: subject.symbol};
}

/** The picker: every index of the shared list as a button, named by its one display name (T-3813: lib/indices.js indexName;
 *  owner 16 Nov 2026: each one, recorded or not; while the list is
 *  unread the Charts index names), and stocks of the loaded ticker universe matching the typed text. */
export function symbolPicks({universe = null, query = '', limit = 12, indices = null} = {}) {
  const typed = String(query || '').trim();
  return {
    indices: (indices || INDICES.map(i => ({...i, recorded: true})))
      .map(i => ({symbol: i.symbol, label: indexName(i.symbol, i.label), recorded: i.recorded !== false})),
    stocks: typed ? stockChoices(universe || {}, typed, limit) : [],
  };
}

/** The idea's result in words, from its own status and realised legs (paper: an idea, not your trade). */
export function ideaResult(idea = {}) {
  const status = up(idea.status);
  const legs = Array.isArray(idea.realised_legs) ? idea.realised_legs.filter(l => isNum(l?.return_pct)) : [];
  const total = legs.reduce((sum, l) => sum + l.return_pct, 0);
  const hit = isNum(idea.targets_hit) ? idea.targets_hit : 0;
  const open = ['ACTIVE', 'TRIGGERED', 'PENDING', 'APPROACHING', 'WATCH', 'T1', 'T2', 'T3'].includes(status);
  const parts = [];
  if (open) parts.push(hit ? `Open · ${hit} target${hit > 1 ? 's' : ''} reached` : 'Open');
  else if (status) parts.push(plainLabel(status));
  else parts.push('Status not recorded');
  if (!open && hit) parts.push(`${hit} target${hit > 1 ? 's' : ''} reached`);
  if (legs.length) parts.push(`${signedNumber(total)}% booked`);
  else if (!open) parts.push('no exit recorded');
  return {text: parts.join(' · '), open, tone: legs.length ? (total > 0 ? 'win' : total < 0 ? 'loss' : 'flat') : open ? 'open' : 'none'};
}

/** Does this idea belong to the symbol (a stock idea on it, or an option idea on its underlying)? */
export function ideaOnSymbol(idea, symbol) {
  const want = up(symbol);
  return [idea?.contract?.underlying, idea?.underlying, idea?.symbol].some(v => up(v) === want);
}

/** T-3218 (owner 7 Nov 2026: action first): the past-ideas card's one line, how many are open now and how the closed ones
 *  ended ("1 open now · of 3 closed: 2 booked a gain, 1 a loss"); the list itself is the card's drawer. Paper results. */
export function ideasLead(rows = []) {
  const open = rows.filter(r => r.result.open).length;
  const closed = rows.filter(r => !r.result.open);
  const n = tone => closed.filter(r => r.result.tone === tone).length;
  // T-3813 (17 Nov 2026: "of 4 closed: 4 no gain or loss recorded"): a closed idea with no exit on paper says its result
  // was not recorded; one with exits that netted 0 broke even
  const none = closed.length - n('win') - n('loss') - n('flat');
  if (closed.length && none === closed.length) {
    return [open ? `${open} open now` : 'None open now', `${closed.length} closed, no paper result recorded (no paper exit price was saved)`].join(' · ');
  }
  const ended = [n('win') ? `${n('win')} booked a gain` : '', n('loss') ? `${n('loss')} a loss` : '', n('flat') ? `${n('flat')} broke even` : '',
    none ? `${none} with no paper result recorded` : ''].filter(Boolean).join(', ');
  return [open ? `${open} open now` : 'None open now', closed.length ? `of ${closed.length} closed: ${ended}` : ''].filter(Boolean).join(' · ');
}

/** Our past ideas on this symbol, newest first, each with how it ended ("Past ideas on <symbol>", design 8.3). */
export function ideasSection({subject, ideas = null}) {
  const base = {id: 'ideas', title: SECTION_TITLES.ideas(subject.label), urgency: 'info'};
  if (ideas?.loading && !ideas?.data) return {...base, ...loading('our ideas')};
  if (ideas?.error && !ideas?.data) return {...base, ...unavailable(`Ideas unavailable: ${ideas.error}`)};
  const list = (Array.isArray(ideas?.data) ? ideas.data : ideas?.data?.ideas || ideas?.data?.items || [])
    .filter(i => ideaOnSymbol(i, subject.symbol));
  if (!list.length) return {...base, state: 'empty', reason: `No MarketMind ideas on ${subject.label} in the recent list.`};
  const rows = list.slice(0, IDEAS_SHOWN).map(i => {
    const result = ideaResult(i);
    const name = i.contract?.display_name || i.display_name || i.symbol || subject.symbol;
    return {id: String(i.idea_id || i.id || `${name}:${i.entry_at || ''}`), name: String(name),
      side: i.side ? plainLabel(i.side) : '', family: i.family ? plainLabel(i.family) : '',
      when: i.opened_session ? istDate(`${i.opened_session}T12:00:00+05:30`) : i.entry_at ? istDate(i.entry_at) : '',
      entry: isNum(i.entry) ? numberText(i.entry) : '—', result};
  });
  const open = rows.filter(r => r.result.open).length;
  return {...base, urgency: open ? 'watch' : 'info', state: 'ok', rows, lead: ideasLead(rows), more: Math.max(0, list.length - rows.length),
    note: 'Ideas are scored on paper: how the idea played out, not your own trade.'};
}

/** The named slot for "Ask about this" (T-2450 chat, opened with the mm:ask event). */
export function askSection({subject}) {
  return {id: 'ask', title: SECTION_TITLES.ask, urgency: 'info', state: 'slot', subject: subject.symbol, label: subject.label || subject.symbol, reason: ASK_SLOT_TEXT};
}

/**
 * The research cards for one symbol: {subject, sections} with sections in the research order of this market phase
 * (order.json "research"; a section holding a watch item moves ahead of info ones). `reads` = {ideas} as
 * {data, loading, error}.
 */
export function researchPageModel({symbol, reads = {}, phase = 'session'}) {
  const subject = researchSymbol(symbol) || researchSymbol(DEFAULT_SYMBOL);
  const sections = [
    ideasSection({subject, ideas: reads.ideas}),
    askSection({subject}),
  ];
  return {subject, sections: orderedSections(RESEARCH_PAGE, phase, sections, s => s.urgency)};
}

/** Owner 30 Oct 23:30: typed text that names an option contract (a strike and CE / PE / CALL / PUT) is searched as a
 *  contract too (GET /api/ideas/watch/search: the Kite instrument list in memory, no Kite call per keystroke). */
export const contractSearchUrl = q => `${ideasBaseUrl()}/api/ideas/watch/search?${new URLSearchParams({q: String(q || '').slice(0, 80)})}`;
export const looksLikeContract = text => /\d{3,6}/.test(String(text || '')) && /\b(CE|PE|CALL|PUT)\b/i.test(String(text || ''));
/** A contract opens on Charts (parseChartLink: /charts?symbol=<Kite symbol>&exchange=NFO|BFO). */
export const contractChartHref = c => `/charts?${new URLSearchParams({symbol: c.tradingsymbol, exchange: c.exchange || 'NFO'}).toString()}`;
/** The symbol on the Charts page (an index by its name, a stock by its symbol: parseChartLink). */
export const chartHref = symbol => `/charts?${new URLSearchParams({symbol: String(symbol || '')}).toString()}`;
/** The symbol's stories on the News page (`/news?symbol=`, the News page's filter). */
// T-2456 part 2: the stock's one quote read (market-data's NSE batch through the read-only relay, lib/relay-paths.js)
export const stockQuoteUrl = symbol => `${RELAY}/market/quotes?${new URLSearchParams({symbols: `NSE:${String(symbol || '').toUpperCase()}`})}`;
export const newsHref = symbol => `/news?${new URLSearchParams({symbol: String(symbol || '')}).toString()}`;
