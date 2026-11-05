// T-1402 P3 / T-2507 (design 8.2): the Dashboard's KPI strip on the one-layout template. Pure: the page's read model
// (Dashboard.jsx buildView) in, the six KPIs out in the design's order (Opening gap, Market trend, Stocks up / down,
// Sectors up, Next event, News on your trades), each with its source field, its age and its colour rule. No index price,
// India VIX, session, Kite, open risk or day net here: the header strip and Trades show them once. Unit-tested in
// tests/dashboard.test.jsx.
import {isNum, nextEvent, withoutUnavailable} from './model';
import {signedNumber, moveText} from '../../lib/ui-core/money.js';
import {monitorSymbols, storiesAbout} from '../../lib/story-match.js';

/** T-2567: each KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do when it
 *  is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const DASHBOARD_KPI_HELP = Object.freeze({
  gap: 'How far NIFTY 50 opened above or below yesterday’s close, in points, from the exchange’s index prices (before the open, the pre-open price). Amber means it opened lower: read the NIFTY plan’s levels before acting on an idea.',
  trend: 'The market trend of this morning’s plan (up, down or sideways), from the ideas service’s trend check on NIFTY. Amber means the reading is old: check the plan’s time before relying on it.',
  stocks: 'How many NIFTY 50 companies are up and how many are down now, of those with a price, from the exchange’s index feed. Amber means more are falling than rising: read it as the market’s mood, not a signal.',
  sectors: 'How many sectors of the selected index are up on average, and which one leads, from company prices. Amber means fewer than half are up: check whether your trades sit in the weak sectors.',
  event: 'The next market event (a results day, a policy decision or an expiry), from the exchange and central bank calendar the morning plan reads. It is never red; an event close to now can move prices fast, so check your stops before it.',
  news: 'How many news stories name a stock of your open trades or of an idea waiting on the Desk, from the news feed. It is never red; above zero, read those stories on the News page.',
});

const n = v => Number(v);
// the phases before the open (lib/session-phase.js ids): the market trend is said once, in the Morning brief (T-2860)
const BEFORE_OPEN = new Set(['EARLY', 'PREOPEN']);

/** News on the trader's own trades and waiting ideas: the count of stories that name one of their symbols (the one
 *  story matcher, lib/story-match.js); the stories themselves are read on the News page. */
export function newsView(news, monitor) {
  const body = news?.data || null;
  const items = Array.isArray(body?.items) ? body.items : [];
  const mine = monitorSymbols(monitor);
  const byMine = storiesAbout(items, mine);   // T-2507 audit M10: the one story-to-symbol matcher
  const about = new Set([...byMine.values()].flat());
  return {available: Boolean(body), error: news?.error || '', loading: !body && !news?.error, asOf: body?.fetchedAt || null,
    count: about.size, named: [...byMine.keys()], symbols: mine};
}

/** The phase-aware opening gap (design 8.2): the indicative pre-open price against the close before 09:15 (the
 *  schedule's open), the gap in points after it; "Closed until Mon 09:15" on a weekend or a holiday. */
function openingGap(view) {
  if (view.closedUntil) return {value: view.closedUntil.text.replace(/^Closed until /, ''), unit: '', change: 'market closed', state: 'info', label: 'Closed until'};
  const g = view.gap || {};
  if (!isNum(g.value)) return {value: null, reason: withoutUnavailable(g.text || 'not known')};
  const pre = g.basis === 'indicative_preopen';
  return {value: isNum(g.pts) ? signedNumber(g.pts, 0) : null, unit: 'pts', change: pre ? `pre-open price vs close · ${moveText(g.value, 2)}` : moveText(g.value, 2),
    changeValue: g.value, numeric: g.value, rules: [{op: '<', value: 0, state: 'act'}, {op: '>', value: 0, state: 'ok'}]};
}

/** The six KPIs in the design's order (8.2); five before the open (the trend is the Morning brief's line, T-2860). */
export function dashboardKpis(view) {
  const closed = Boolean(view.closed);
  const stale = view.staleSeconds ?? undefined;
  const indexAsOf = view.indexAsOf || null;
  const indexError = view.indexError || '';
  const b = view.breadth;
  const unavailable = reason => ({value: null, reason});

  const {label: gapLabel, ...gap} = openingGap(view);

  const trend = view.trend || {};
  const trendKpi = view.planLoading ? {value: null, loading: true}
    : trend.value ? {value: trend.value, state: trend.stale ? 'act' : 'info', change: trend.stale || undefined, reason: trend.reason}
      : unavailable(withoutUnavailable(trend.reason || 'no market trend reading'));

  const stocks = isNum(b?.advances) && isNum(b?.declines)
    ? {value: `${b.advances} / ${b.declines}`, change: isNum(b.quoted) ? `of ${b.quoted}` : 'of ?', numeric: n(b.advances) - n(b.declines),
      rules: [{op: '<', value: 0, state: 'act'}, {op: '>', value: 0, state: 'ok'}]}
    : unavailable(indexError || 'breadth not in the index feed');

  const sectors = view.sectors || [];
  const up = sectors.filter(s => s.avg > 0).length;
  // T-2173 (live 29 Oct: 'Building le…'): the leading sector is a word, never cut with an ellipsis; the tile wraps it
  const best = sectors[0];
  const sectorsUp = sectors.length
    ? {value: String(up), unit: `of ${sectors.length}`, change: best ? `${best.label} leads` : '', numeric: up - sectors.length / 2,
      rules: [{op: '<', value: 0, state: 'act'}, {op: '>', value: 0, state: 'ok'}]}
    : unavailable(view.heatError || 'needs company quotes');

  const ev = nextEvent(view.events);
  const eventKpi = view.planLoading ? {value: null, loading: true}
    : ev ? {value: ev.text, change: `${ev.when}${ev.more > 0 ? ` · ${ev.more} more` : ''}`, state: 'info'}
      : view.events?.groups?.length ? {value: 'None listed', change: view.events.groups.at(-1).when, state: 'info'}
        : unavailable(view.planError ? `pre-market plan: ${view.planError}` : 'the event calendar was not read');

  const news = view.news || {};
  const newsKpi = news.loading ? {value: null, loading: true}
    : news.available ? {value: String(news.count), unit: news.count === 1 ? 'story' : 'stories',
      change: news.named.length ? news.named.join(', ') : news.symbols.length ? 'none named' : 'no trades or ideas',
      state: news.count ? 'dec' : 'info'}
      : unavailable(news.error ? `news feed: ${news.error}` : 'news feed not read');

  return [
    {id: 'gap', label: gapLabel || 'Opening gap', ...gap, asOf: indexAsOf, staleAfterS: stale, closed,
      help: DASHBOARD_KPI_HELP.gap,
      source: 'NIFTY 50 opening price from the exchange’s index feed (before the open, the pre-open price) against yesterday’s close; the next session from the exchange calendar'},
    {id: 'trend', label: 'Market trend', ...trendKpi, asOf: trend.asOf || view.planAsOf || null, staleAfterS: 24 * 3600, help: DASHBOARD_KPI_HELP.trend,
      source: 'This morning’s plan from the ideas service: its trend check on NIFTY'},
    {id: 'stocks', label: 'Stocks up / down', ...stocks, asOf: indexAsOf, staleAfterS: stale, closed, help: DASHBOARD_KPI_HELP.stocks,
      source: 'NIFTY 50 companies up and down, of those with a price, from the exchange’s index feed'},
    {id: 'sectors', label: 'Sectors up', ...sectorsUp, asOf: view.heatAsOf || null, staleAfterS: stale, closed, help: DASHBOARD_KPI_HELP.sectors,
      source: 'Prices of the selected index’s companies, averaged by sector'},
    {id: 'event', label: 'Next event', ...eventKpi, asOf: view.planAsOf || null, staleAfterS: 24 * 3600, help: DASHBOARD_KPI_HELP.event,
      source: 'The morning plan’s calendar: the official event calendar, expiries listed by Kite, NSE results, NSE holidays and special sessions (each event names its own source); after the close, the next session’s events'},
    {id: 'news', label: 'News on your trades', ...newsKpi, asOf: news.asOf || null, staleAfterS: 900, help: DASHBOARD_KPI_HELP.news,
      source: 'News feed: stories that name your symbols (Desk monitor, open trades and waiting ideas)'},
  ].filter(k => !(k.id === 'trend' && BEFORE_OPEN.has(view.phase?.id)))   // T-2860: before 09:15 the trend is the Morning brief's
    .map(k => (view.indexLoading && ['gap', 'stocks'].includes(k.id) && !view.closedUntil ? {...k, value: null, loading: true, change: undefined, reason: undefined}
    : k.value === null && !k.loading ? {...k, change: undefined} : k));   // T-584: reading, not "Not available", before the first index answer
}
