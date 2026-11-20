// T-1402 P3 / T-2507 (design 8.2): the Dashboard's KPI strip on the one-layout template. Pure: the page's read model
// (Dashboard.jsx buildView) in, the six KPIs out in the design's order (Opening gap, Market trend, Stocks up / down,
// Sectors up, Next event, News on your trades), each with its source field, its age and its colour rule. No index price,
// India VIX, session, Kite, open risk or day net here: the header strip and Trades show them once. Unit-tested in
// tests/dashboard.test.jsx.
import {isNum, nextEvent, withoutUnavailable} from './model';
import {signedNumber, moveText} from '../../lib/ui-core/money.js';
import {monitorSymbolSets, storiesAbout, storiesMentioning} from '../../lib/story-match';

/** T-2567: each KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do when it
 *  is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const DASHBOARD_KPI_HELP = Object.freeze({
  gap: 'NIFTY 50 open vs yesterday’s close, in points, from the exchange. Amber: opened lower.',
  trend: 'Up, down or sideways, from the live trend check on NIFTY. Amber: the reading is old.',
  stocks: 'Companies of the chosen index up and down, from the exchange. Amber: more falling than rising.',
  sectors: 'Sectors up on average and the leader, from company prices. Amber: fewer than half up.',
  event: 'Next results day, policy decision or expiry, from the exchange calendar. Never red or amber.',
  news: 'Trade and idea news, from the feed; held stocks are counted on Trades › Holdings. Never red.',
});

const n = v => Number(v);
// the phases before the open (lib/session-phase.ts ids): the market trend is said once, in the Morning brief (T-2860)
const BEFORE_OPEN = new Set(['EARLY', 'PREOPEN']);

/** News on the trader's own trades and waiting ideas: the count of stories that name one of their symbols (the one
 *  story matcher, lib/story-match.ts); the stories themselves are read on the News page. */
export function newsView(news, monitor) {
  const body = news?.data || null;
  const items = Array.isArray(body?.items) ? body.items : [];
  const sets = monitorSymbolSets(monitor);
  const mine = [...new Set([...sets.trades, ...sets.ideas])];
  const byMine = storiesAbout(items, mine);   // T-2507 audit M10: the one story-to-symbol matcher
  // owner 16 Nov 2026: a list article that only mentions one of them is "also mentioned in", never counted as its news
  const mentioned = storiesMentioning(items, mine);
  const told = new Set([...byMine.values()].flat());
  const alsoIn = new Set([...mentioned.values()].flat().filter(s => !told.has(s))).size;
  const about = new Set([...byMine.values()].flat());
  // the count says what it counts: stories on open trades and on trade ideas, apart (held stocks are not read here)
  const storiesOn = syms => new Set(syms.flatMap(s => byMine.get(s) || [])).size;
  return {available: Boolean(body), error: news?.error || '', loading: !body && !news?.error, asOf: body?.fetchedAt || null,
    count: about.size, named: [...byMine.keys()], symbols: mine, onTrades: storiesOn(sets.trades), onIdeas: storiesOn(sets.ideas),
    alsoIn, alsoNamed: [...mentioned.keys()]};
}

/** "RELIANCE · 0 on open trades, 1 on trade ideas": the names, then the two counts apart (a story on both counts in each). */
export function newsCountWords(news) {
  if (!news.symbols.length) return 'no open trades or trade ideas';
  const also = news.alsoIn ? ` · also mentioned in ${news.alsoIn} list ${news.alsoIn === 1 ? 'article' : 'articles'}` : '';
  // T-3799 (owner 17 Nov 2026: "0 stories · none named · 0 on open trades, 0 on trade ideas"): nothing found is one
  // plain line; the split is said only when there is a story to split
  if (!news.named.length) return `No story names your trades or ideas${also}`;
  const split = `${news.onTrades} on open trades, ${news.onIdeas} on trade ideas`;
  return `${news.named.join(', ')} · ${split}${also}`;
}

/** Up / down / the rest add to the total quoted: "unchanged" only when the feed sends that count, otherwise the rest is
 *  "unchanged or unread" (no move read against yesterday's close); nothing left over says only "of <quoted>". */
export function breadthRestWords(b) {
  if (!isNum(b?.quoted)) return 'total not supplied';
  const parts = [];
  if (isNum(b.unchanged)) parts.push(`${b.unchanged} unchanged`);
  if (b.rest > 0) parts.push(`${b.rest} ${isNum(b.unchanged) ? 'unread' : 'unchanged or unread'}`);
  return parts.length ? `${parts.join(', ')} · of ${b.quoted}` : `of ${b.quoted}`;
}

/** The phase-aware opening gap (design 8.2): the indicative pre-open price against the close before 09:15 (the
 *  schedule's open), the gap in points after it; "Closed until Mon 09:15" on a weekend or a holiday. */
function openingGap(view) {
  if (view.closedUntil) return {value: view.closedUntil.text.replace(/^Closed until /, ''), unit: '', change: 'market closed', state: 'info', label: 'Closed until'};
  const g = view.gap || {};
  // T-3799 (owner 17 Nov 2026: "Opening gap: Not available" while the header and the brief carry the GIFT NIFTY
  // estimate): before the first pre-open price, market-data's one GIFT NIFTY estimate (gift_nifty.implied_gap_pct),
  // labelled an estimate; the real gap replaces it once a current-day price arrives
  const est = view.gift && view.gift.status === 'OK' && isNum(view.gift.implied_gap_pct) ? n(view.gift.implied_gap_pct) : null;
  if (!isNum(g.value) && est !== null && BEFORE_OPEN.has(view.phase?.id)) {
    return {value: `about ${signedNumber(est, 1, '%')}`, unit: '', change: 'GIFT NIFTY estimate, against the NSE NIFTY close', state: 'info', label: 'Expected opening gap'};
  }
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
  // T-4020: the tile says whether the reading is live and when the index is pulling back; its drawer says what it rests on
  const named = trend.indexLabel || trend.index;
  const trendChange = trend.stale || (trend.other ? `${named} only` : trend.pullback ? 'Pulling back' : trend.live ? `${named} · live` : undefined);
  // T-4020 (live 19 Nov 2026: 'still no facts it rests on'): the drawer lists what the verdict rests on; a reading that
  // stored none says so instead of showing nothing; under another index's chip it says the trend is not read for it
  const rests = trend.facts?.length ? trend.facts : trend.value ? ['This reading stored no reasons.'] : [];
  const otherLine = trend.other ? `The trend check reads ${named} only; it is not read for ${trend.other}.` : '';
  const trendKpi = view.planLoading ? {value: null, loading: true}
    : trend.value ? {value: trend.value, state: trend.stale ? 'act' : 'info', change: trendChange, reason: trend.reason,
      detailLines: [otherLine, trend.read, ...rests, trend.other ? '' : trend.pullback].filter(Boolean)}
      : unavailable(withoutUnavailable(trend.reason || 'no market trend reading'));

  // T-3799 (owner 17 Nov 2026: "0 / 0 · 50 unchanged or unread" before the open read as a fact): before the open no
  // company has moved yet and the feed serves no last-session count, so the tile says when the count starts
  const notYet = BEFORE_OPEN.has(view.phase?.id) && isNum(b?.advances) && isNum(b?.declines) && n(b.advances) + n(b.declines) === 0;
  // T-3901: the count names whose it is (the chosen index's own companies, else NIFTY 50's, said so)
  const whose = b?.who ? `${b.who} · ` : '';
  const stocks = notYet ? {value: null, reason: `counts start at ${view.opensAt ? `the ${view.opensAt} open` : 'the open'}`}
    : isNum(b?.advances) && isNum(b?.declines)
    ? {value: `${b.advances} / ${b.declines}`, change: `${whose}${breadthRestWords(b)}`, numeric: n(b.advances) - n(b.declines),
      rules: [{op: '<', value: 0, state: 'act'}, {op: '>', value: 0, state: 'ok'}]}
    : unavailable(indexError || 'breadth not in the index feed');

  const sectors = view.sectors || [];
  const up = sectors.filter(s => s.avg > 0).length;
  // T-2173 (live 29 Oct: 'Building le…'): the leading sector is a word, never cut with an ellipsis; the tile wraps it
  const best = sectors[0];
  // T-3901: the leader names the list the sectors come from; an index with no company list says so in its own name
  const of = view.sectorsOf || {};
  const sectorsUp = of.missing ? unavailable(of.missing)
    : sectors.length
    ? {value: String(up), unit: `of ${sectors.length}`, change: best ? `${best.label} leads${of.who ? ` · ${of.who}` : ''}` : '', numeric: up - sectors.length / 2,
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
      change: newsCountWords(news),
      state: news.count ? 'dec' : 'info'}
      : unavailable(news.error ? `news feed: ${news.error}` : 'news feed not read');

  return [
    {id: 'gap', label: gapLabel || 'Opening gap', ...gap, asOf: indexAsOf, staleAfterS: stale, closed,
      help: DASHBOARD_KPI_HELP.gap,
      source: 'NIFTY 50 open (pre-open before 9:15) vs yesterday’s close, from the exchange'},
    {id: 'trend', label: 'Market trend', ...trendKpi, asOf: trend.asOf || view.planAsOf || null, staleAfterS: 24 * 3600, help: DASHBOARD_KPI_HELP.trend,
      source: `The ideas service’s trend check on ${named || 'NIFTY'} 5-minute bars, re-read through the session`},
    {id: 'stocks', label: 'Stocks up / down', ...stocks, asOf: indexAsOf, staleAfterS: stale, closed, help: DASHBOARD_KPI_HELP.stocks,
      source: b?.who && b.who !== 'NIFTY 50' ? `${b.who} companies up and down, from their live quotes`
        : 'NIFTY 50 companies up and down, of those with a price, from the exchange’s index feed'},
    {id: 'sectors', label: 'Sectors up', ...sectorsUp, asOf: view.heatAsOf || null, staleAfterS: stale, closed, help: DASHBOARD_KPI_HELP.sectors,
      source: 'Prices of the selected index’s companies, averaged by sector'},
    {id: 'event', label: 'Next event', ...eventKpi, asOf: view.planAsOf || null, staleAfterS: 24 * 3600, help: DASHBOARD_KPI_HELP.event,
      source: 'Morning plan calendar: events, Kite expiries, NSE results, holidays · after close: next day'},
    {id: 'news', label: 'News on your trades', ...newsKpi, asOf: news.asOf || null, staleAfterS: 900, help: DASHBOARD_KPI_HELP.news,
      source: 'News feed: stories that name your open trades or waiting trade ideas (not your holdings)'},
  ].filter(k => !(k.id === 'trend' && BEFORE_OPEN.has(view.phase?.id)))   // T-2860: before 09:15 the trend is the Morning brief's
    .map(k => (view.indexLoading && ['gap', 'stocks'].includes(k.id) && !view.closedUntil ? {...k, value: null, loading: true, change: undefined, reason: undefined}
    : k.value === null && !k.loading ? {...k, change: undefined} : k));   // T-584: reading, not "Not available", before the first index answer
}
