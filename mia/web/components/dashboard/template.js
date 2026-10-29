// T-1402 P3 (T-1394 section 6.1): the Dashboard's KPI strip on the one-layout template. Pure: the page's read model
// (Dashboard.jsx buildView) in, the six KPIs out, each with its source field, its age and its colour rule. No index
// price, India VIX, session, Kite or open risk here: those live once, in the Market & status panel. Unit-tested in
// tests/dashboard.test.jsx.
import {kpiMoney} from '../../lib/ui-core/money.js';
import {isNum, price, signedPct, withoutUnavailable} from './model';
import {WHY} from './teaching';

const n = v => Number(v);
// KPI text budget (layout.json text.kpiChangeMax = 12): a change longer than that is cut with an ellipsis
const fit = (text, max = 12) => (String(text).length <= max ? String(text) : `${String(text).slice(0, max - 1)}…`);

/** The trader's symbols: the underlyings of the open trades and of the ideas waiting on the Desk (monitor payload). */
export function mySymbols(monitor) {
  const out = new Set();
  const under = v => String(v || '').toUpperCase().match(/^[A-Z&-]+/)?.[0] || '';
  for (const row of monitor?.active || []) {
    const s = row.underlying || row.symbol || under(row.tradingsymbol);
    if (s) out.add(String(s).toUpperCase());
  }
  for (const item of monitor?.queue?.items || []) {
    const s = item.symbol || item.payload?.contract?.underlying || under(item.payload?.contract?.tradingsymbol);
    if (s) out.add(String(s).toUpperCase());
  }
  return [...out];
}

const tickersOf = story => (Array.isArray(story?.tickers) ? story.tickers : [])
  .map(t => String(typeof t === 'string' ? t : t?.symbol || t?.ticker || '').toUpperCase()).filter(Boolean);

/** Market news for the page: the newest stories (one card), and the ones naming the trader's symbols (one KPI). */
export function newsView(news, monitor) {
  const body = news?.data || null;
  const items = Array.isArray(body?.items) ? body.items : [];
  const mine = new Set(mySymbols(monitor));
  const time = s => Date.parse(s?.publishedAt || s?.published_at || '') || 0;
  const newest = [...items].sort((a, b) => time(b) - time(a));
  const about = newest.filter(s => tickersOf(s).some(t => mine.has(t)));
  const named = [...new Set(about.flatMap(s => tickersOf(s).filter(t => mine.has(t))))];
  return {available: Boolean(body), error: news?.error || '', loading: !body && !news?.error, asOf: body?.fetchedAt || null,
    stories: newest, about, named, symbols: [...mine]};
}

/**
 * The six KPIs in the designer's order (spec 6.1): Stocks up / down, Sectors up, NIFTY range today, My day net,
 * News on your stocks, Gap at the open (6th: hidden at 1366, one click away in the 5th KPI's drawer).
 */
export function dashboardKpis(view) {
  const closed = Boolean(view.closed);
  const stale = view.staleSeconds ?? undefined;
  const indexAsOf = view.indexAsOf || null;
  const indexError = view.indexError || '';
  const b = view.breadth;
  const nifty = view.nifty;
  const unavailable = reason => ({value: null, reason});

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

  // a zero-width pre-open tick (high = low) is not a day range yet
  const range = nifty && isNum(nifty.high) && isNum(nifty.low) && n(nifty.high) > n(nifty.low)
    ? {value: (n(nifty.high) - n(nifty.low)).toLocaleString('en-IN', {maximumFractionDigits: 0}), unit: 'pts', change: fit(`low ${price(nifty.low, 0)}`)}
    : unavailable(indexError || (nifty && isNum(nifty.high) && n(nifty.high) === n(nifty.low) ? 'one price so far: no day range yet' : 'NIFTY high and low not in the index feed'));

  const day = view.yourDay || {};
  const myDay = day.loading ? {value: null, loading: true}
    : day.private ? {value: 'Private', change: 'owner only', state: 'info'}
    : isNum(day.net) ? {value: kpiMoney(day.net, {sign: true}), change: isNum(day.trades) ? fit(`${day.wins ?? '?'} of ${day.trades} won`) : '',
      changeValue: day.net, changeKind: 'money', numeric: day.net, rules: [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}]}
      : unavailable(day.contractReason ? `net not known: ${day.contractReason}` : withoutUnavailable(day.sub || 'Trade Tracker day summary not available'));

  const news = view.news || {};
  const newsKpi = news.loading ? {value: null, loading: true}
    : news.available ? {value: String(news.about.length), unit: news.about.length === 1 ? 'story' : 'stories',
      change: news.named.length ? fit(news.named.join(', ')) : news.symbols.length ? 'none named' : 'no trades open',
      state: news.about.length ? 'dec' : 'info'}
      : unavailable(news.error ? `news feed: ${news.error}` : 'news feed not read');

  const g = view.gap || {};
  const gap = isNum(g.value)
    ? {value: `${g.value > 0 ? '+' : g.value < 0 ? '−' : ''}${Math.abs(g.value).toFixed(2)}`, unit: '%', change: g.value > 0 ? 'gap up' : g.value < 0 ? 'gap down' : 'flat open',
      changeValue: g.value}
    : unavailable(withoutUnavailable(g.text || 'not known'));

  return [
    {id: 'stocks', label: 'Stocks up / down', ...stocks, asOf: indexAsOf, staleAfterS: stale, closed, help: WHY.breadth,
      source: 'market/indices breadth.advances / declines / constituents_quoted (the shell\'s one read)'},
    {id: 'sectors', label: 'Sectors up', ...sectorsUp, asOf: view.heatAsOf || null, staleAfterS: stale, closed, help: WHY.sectors,
      source: 'dashboard members + quotes: sector averages of the selected index'},
    {id: 'range', label: 'NIFTY range today', ...range, asOf: indexAsOf, staleAfterS: stale, closed,
      help: 'How far NIFTY 50 has travelled today: high minus low, in points. A range, not the price (the price is in the Market panel).',
      source: 'market/indices indices[NIFTY].high - low'},
    // T-2113: the tile's age is the day net's own as-of (its oldest price), closed / STALE as the Tracker says
    {id: 'day', label: 'My day, net', ...myDay, staleAfterS: 120, ...(day.dayNet?.age || {asOf: view.monitorAsOf || null}), help: WHY.day,
      source: `Trade Tracker day_net (monitor closed_today.day): ${day.dayNet?.source || 'realised + open P&L - charges paid today'}`},
    {id: 'news', label: 'News on your stocks', ...newsKpi, asOf: news.asOf || null, staleAfterS: 900,
      help: 'Stories in the news feed that name a stock you hold or an idea waiting on the Desk (the feed links a story to a stock when the story names it).',
      source: 'News feed: stories that name your symbols (Desk monitor, active and queued)'},
    {id: 'gap', label: 'Gap at the open', ...gap, asOf: indexAsOf, staleAfterS: stale, closed,
      help: 'Today\'s open (indicative during the pre-open) against the previous close. Not known before pre-open prices arrive.',
      source: 'market/indices indices[NIFTY].open vs previous_close'},
  ].map(k => (view.indexLoading && ['stocks', 'range', 'gap'].includes(k.id) ? {...k, value: null, loading: true, change: undefined, reason: undefined}
    : k.value === null && !k.loading ? {...k, change: undefined} : k));   // T-584: reading, not "Not available", before the first index answer
}

/** A move with its sign and arrow ("▲ +0.75%"), for card rows. */
export const moveText = v => signedPct(v);
