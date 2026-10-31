// T-2449 (owner 30 Oct 2026, redesign 6/7): Market insight is ONE research page per symbol. The trader picks an index or a
// stock and reads, in the page's urgency order (mia/config/ui/order.json "research"): price and chart, key levels, the
// options picture, our past ideas on it and how they ended, news on it, and the "Ask about this" slot (T-2450 adds the
// chat). Pure: no fetch, no React. Every figure comes from a read the app already makes:
// - the symbol list: Charts' ticker universe (DATASETS.tickerUniverse, the instrument list already loaded; no Kite call
//   per keystroke) and the four NSE option indices (components/chart/model INDICES);
// - the price: the shell's ONE /api/market/indices copy (indices) or, for a stock, the Contract quick view's own price;
// - key levels: the levels today's ideas draw on Charts (lib/chart-history ideaLevelsFor) and the option walls;
// - the options picture: market-data's oi/analytics read (insight_data; option chains are recorded for the option
//   indices only, config/instruments.yaml option_root), with the snapshot timeline's labelled gaps (T-2424);
// - news: the News page's cached read, filtered to stories matched to this symbol;
// - past ideas: the Orchestrator's ideas list (newest first), with each idea's own status and realised legs.
// Decision support only: nothing here approves, sizes or orders anything.
import {INDICES} from '@/components/chart/model';
import {isIndexSymbol} from '@/components/chart/quick-contract';
import {stockChoices} from '@/components/chart/stock-search';
import {ideaLevelsFor} from '@/lib/chart-history';
import {istDate, istDateTime} from '@/lib/ist-format';
import {signedNumber} from '@/lib/ui-core/money.js';
import {storiesAbout} from '@/lib/story-match';
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import {orderedSections} from '@/lib/urgency';
import {wallsSummary} from '@/lib/option-context';

export const RESEARCH_PAGE = 'research';
export const DEFAULT_SYMBOL = 'NIFTY';
export const SECTION_TITLES = Object.freeze({
  price: 'Price and chart', levels: 'Key levels', options: 'Options picture', ideas: 'Our past ideas',
  news: 'News', ask: 'Ask about this',
});
export const OPTIONS_INDICES_ONLY = 'Options picture available for indices only (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY). MarketMind records option chains for these indices, not for stock options.';
export const ASK_SLOT_TEXT = 'Ask a question about this symbol: the answer uses only the facts MarketMind holds (shown first) and names its source.';
const IDEAS_SHOWN = 8;
const NEWS_SHOWN = 6;
const SYMBOL = /^[A-Z0-9&._-]{1,30}$/;

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const up = v => String(v ?? '').trim().toUpperCase().replace(/^(NSE|BSE):/, '');
const price = v => (isNum(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 2}) : '—');
const unavailable = (reason) => ({state: 'unavailable', reason});
const loading = (what) => ({state: 'loading', reason: `Loading ${what}…`});

/** The chosen symbol in one shape; null for an unreadable value. */
export function researchSymbol(raw) {
  const symbol = up(raw);
  if (!SYMBOL.test(symbol)) return null;
  const index = INDICES.find(i => i.symbol === symbol);
  return {symbol, kind: isIndexSymbol(symbol) ? 'index' : 'stock', label: index?.label || symbol, exchange: 'NSE'};
}

/** The page URL of a symbol. An index also carries ?index= (the Options tool and old links follow it). */
export function researchHref(symbol) {
  const subject = researchSymbol(symbol) || researchSymbol(DEFAULT_SYMBOL);
  const q = new URLSearchParams({symbol: subject.symbol});
  if (subject.kind === 'index') q.set('index', subject.symbol);
  return `/market-insight?${q.toString()}`;
}

/** The symbol of a URL: ?symbol=, else the old ?index= (old option deep links ?q=, ?strike=, ?view=pvo still reach the
 *  Options tool, which reads them itself). */
export function researchFromParams(params = {}) {
  const get = k => (params && typeof params.get === 'function' ? params.get(k) : params?.[k]) || '';
  const subject = researchSymbol(get('symbol') || get('index') || DEFAULT_SYMBOL) || researchSymbol(DEFAULT_SYMBOL);
  return {symbol: subject.symbol};
}

/** The picker: the option indices as buttons, and stocks of the loaded ticker universe matching the typed text. */
export function symbolPicks({universe = null, query = '', limit = 12} = {}) {
  const typed = String(query || '').trim();
  return {
    indices: INDICES.map(i => ({symbol: i.symbol, label: i.label})),
    stocks: typed ? stockChoices(universe || {}, typed, limit) : [],
  };
}

/** Price, day change, time and source. An index reads the shell's index row; a stock's price is the chart card's own. */
export function priceSection({subject, indices = null}) {
  const base = {id: 'price', title: SECTION_TITLES.price, urgency: 'info', chartHref: `/chart?symbol=${encodeURIComponent(subject.symbol)}`};
  if (subject.kind !== 'index') {
    return {...base, state: 'ok', quote: null,
      note: 'Price, its source and today’s chart come from the chart below (the same read as Charts).'};
  }
  if (indices?.loading && !indices?.data) return {...base, ...loading('the index price')};
  const body = indices?.data || null;
  const row = (Array.isArray(body?.indices) ? body.indices : []).find(r => up(r?.symbol) === subject.symbol);
  if (!row || !isNum(row.last)) {
    return {...base, ...unavailable(indices?.error ? `Index price unavailable: ${indices.error}` : `No price for ${subject.label} in the market read.`)};
  }
  const at = body?.orchestrator?.observed_at || row.timestamp || body?.timestamp || null;
  const source = String(body?.source || row.source || '').toUpperCase();
  return {...base, state: 'ok', quote: {
    last: price(row.last), change: signedNumber(row.change), changePct: `${signedNumber(row.percent_change)}%`,
    direction: isNum(row.change) ? (row.change > 0 ? 'up' : row.change < 0 ? 'down' : 'flat') : 'flat',
    at: at ? `${istDateTime(at)} IST` : 'time not reported', source: source ? plainLabel(source) : 'source not reported',
  }};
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
  return {text: parts.join(' · '), open, tone: legs.length ? (total > 0 ? 'win' : total < 0 ? 'loss' : 'flat') : open ? 'open' : 'flat'};
}

/** Does this idea belong to the symbol (a stock idea on it, or an option idea on its underlying)? */
export function ideaOnSymbol(idea, symbol) {
  const want = up(symbol);
  return [idea?.contract?.underlying, idea?.underlying, idea?.symbol].some(v => up(v) === want);
}

/** Our past ideas on this symbol, newest first, each with how it ended. */
export function ideasSection({subject, ideas = null}) {
  const base = {id: 'ideas', title: SECTION_TITLES.ideas, urgency: 'info'};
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
      entry: isNum(i.entry) ? price(i.entry) : '—', result};
  });
  const open = rows.filter(r => r.result.open).length;
  return {...base, urgency: open ? 'watch' : 'info', state: 'ok', rows, more: Math.max(0, list.length - rows.length),
    note: 'Ideas are scored on paper: how the idea played out, not your own trade.'};
}

/** Key levels: today's idea levels (as Charts draws them) and, for an option index, the largest put and call OI strikes. */
export function levelsSection({subject, todayIdeas = null, oi = null, nearWallPct = null}) {
  const base = {id: 'levels', title: SECTION_TITLES.levels, urgency: 'info'};
  const list = Array.isArray(todayIdeas?.data) ? todayIdeas.data : todayIdeas?.data?.ideas || todayIdeas?.data?.items || [];
  const ideaLines = ideaLevelsFor(subject.symbol, list).map(l => ({id: l.id, label: l.title, price: price(l.price), from: 'Today’s idea'}));
  const walls = subject.kind === 'index' ? wallsSummary(oi?.data || null, {spot: oi?.data?.spot_price, nearWallPct}) : null;
  const wallLines = [
    walls?.put ? {id: 'wall-put', label: 'Most put open interest', price: price(walls.put.strike), from: 'Options', near: walls.put.near} : null,
    walls?.call ? {id: 'wall-call', label: 'Most call open interest', price: price(walls.call.strike), from: 'Options', near: walls.call.near} : null,
    isNum(oi?.data?.max_pain) && subject.kind === 'index' ? {id: 'max-pain', label: 'Max pain', price: price(oi.data.max_pain), from: 'Options'} : null,
  ].filter(Boolean);
  const rows = [...ideaLines, ...wallLines];
  if (!rows.length) {
    if (todayIdeas?.loading && !todayIdeas?.data) return {...base, ...loading('key levels')};
    return {...base, state: 'empty', reason: `No idea levels on ${subject.label} today${subject.kind === 'index' ? ' and no option walls yet' : ''}. Market levels (previous day, opening range) are on the chart.`};
  }
  const near = wallLines.some(l => l.near);
  return {...base, urgency: near || ideaLines.length ? 'watch' : 'info', state: 'ok', rows,
    note: walls?.caveat || (wallLines.length ? 'Open interest shows where contracts are open, not support or resistance.' : '')};
}

/** OI, PCR, max pain and walls with the snapshot timeline and its labelled gaps; stocks say plainly there is none. */
export function optionsSection({subject, oi = null}) {
  const base = {id: 'options', title: SECTION_TITLES.options, urgency: 'info'};
  if (subject.kind !== 'index') return {...base, state: 'unavailable', reason: OPTIONS_INDICES_ONLY};
  if (oi?.loading && !oi?.data) return {...base, ...loading('the option chain')};
  const d = oi?.data || null;
  if (!d) return {...base, ...unavailable(oi?.error ? `Option data unavailable: ${oi.error}` : 'Option data unavailable.')};
  const lastSession = Boolean(d.last_session && d.spot_price == null);
  const walls = wallsSummary(d, {spot: d.spot_price});
  const facts = [
    {id: 'pcr', label: 'Puts vs calls (all strikes)', value: isNum(d.pcr) ? d.pcr.toFixed(2) : '—'},
    {id: 'pcr5', label: 'Puts vs calls (5 strikes around the money)', value: isNum(d.pcr_atm_5) ? d.pcr_atm_5.toFixed(2) : '—'},
    {id: 'maxpain', label: 'Max pain', value: price(d.max_pain)},
    {id: 'put', label: 'Most put open interest', value: walls?.put ? price(walls.put.strike) : '—'},
    {id: 'call', label: 'Most call open interest', value: walls?.call ? price(walls.call.strike) : '—'},
    {id: 'atm', label: 'At the money', value: price(d.atm_strike)},
    {id: 'expiry', label: 'Expiry', value: d.expiry ? istDate(`${d.expiry}T12:00:00+05:30`) : '—'},
  ];
  const timeline = Array.isArray(d.timeline) ? d.timeline : [];
  const gaps = Array.isArray(d.timeline_gaps) ? d.timeline_gaps : [];
  return {...base, urgency: gaps.length ? 'watch' : 'info', state: 'ok', facts,
    timeline: {points: timeline.length, first: timeline[0]?.time || null, last: timeline.at(-1)?.time || null},
    gapNote: d.timeline_status || null,
    at: d.timestamp ? `${istDateTime(d.timestamp)} IST` : 'time not reported',
    source: lastSession ? 'Last recorded session (market closed)' : d.source ? plainLabel(d.source) : 'source not reported',
    note: 'Context only: open interest shows where contracts are open, not who holds them.'};
}

/** News stories matched to this symbol (the News page's mapped stories; `symbols` are the NSE symbols they name). */
export function newsSection({subject, news = null, stories = []}) {
  const base = {id: 'news', title: SECTION_TITLES.news, urgency: 'info', href: '/news'};
  if (news?.loading && !stories.length) return {...base, ...loading('news')};
  if (news?.error && !stories.length) return {...base, ...unavailable(`News unavailable: ${news.error}`)};
  const words = subject.kind === 'index' ? [subject.symbol, subject.label.toUpperCase()] : [];
  // T-2507 audit M10: the one story-to-symbol matcher, plus an index's name in the title (indices are rarely tagged)
  const named = new Set(storiesAbout(stories, [subject.symbol]).get(subject.symbol) || []);
  const mine = stories.filter(s => named.has(s) || words.some(w => String(s.title || '').toUpperCase().includes(w)));
  if (!mine.length) return {...base, state: 'empty', reason: `No news matched to ${subject.label} in the last 72 hours.`};
  return {...base, state: 'ok', rows: mine.slice(0, NEWS_SHOWN).map(s => ({id: s.key || s.title, title: s.title, url: s.url || null,
    source: s.outlet || s.attribution || 'source not named', when: s.published || ''})), more: Math.max(0, mine.length - NEWS_SHOWN)};
}

/** The named slot for "Ask about this" (T-2450 chat, opened with the mm:ask event). */
export function askSection({subject}) {
  return {id: 'ask', title: SECTION_TITLES.ask, urgency: 'info', state: 'slot', subject: subject.symbol, reason: ASK_SLOT_TEXT};
}

/**
 * The whole page for one symbol: {subject, sections} with sections in the research order of this market phase
 * (order.json "research"; a section holding a watch item moves ahead of info ones). `reads` = {indices, oi, todayIdeas,
 * ideas, news} as {data, loading, error}; `stories` = the mapped news stories.
 */
export function researchPageModel({symbol, reads = {}, stories = [], phase = 'session', nearWallPct = null}) {
  const subject = researchSymbol(symbol) || researchSymbol(DEFAULT_SYMBOL);
  const sections = [
    priceSection({subject, indices: reads.indices}),
    levelsSection({subject, todayIdeas: reads.todayIdeas, oi: reads.oi, nearWallPct}),
    optionsSection({subject, oi: reads.oi}),
    ideasSection({subject, ideas: reads.ideas}),
    newsSection({subject, news: reads.news, stories}),
    askSection({subject}),
  ];
  return {subject, sections: orderedSections(RESEARCH_PAGE, phase, sections, s => s.urgency)};
}

/** Owner 30 Oct 23:30: typed text that names an option contract (a strike and CE / PE / CALL / PUT) is searched as a
 *  contract too (the in-memory contract search of the outside-call watchlist, T-2435). */
export const looksLikeContract = text => /\d{3,6}/.test(String(text || '')) && /\b(CE|PE|CALL|PUT)\b/i.test(String(text || ''));
/** A contract opens on Charts (parseChartLink: /chart?symbol=<Kite symbol>&exchange=NFO|BFO). */
export const contractChartHref = c => `/chart?${new URLSearchParams({symbol: c.tradingsymbol, exchange: c.exchange || 'NFO'}).toString()}`;
/** The symbol on the Charts page (an index by its name, a stock by its symbol: parseChartLink). */
export const chartHref = symbol => `/chart?${new URLSearchParams({symbol: String(symbol || '')}).toString()}`;
