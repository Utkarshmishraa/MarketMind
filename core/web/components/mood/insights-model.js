// T-3747: the News › Insights page model (pure; tests/mood-view.test.jsx, tests/t4050-news-insights.test.jsx).
// T-4050 (owner 17 Nov 2026: '71 companies details and news but what to make out of that news is not making any sense';
// the same market-backdrop sentences under every company): the market backdrop (breadth of the whole F&O market, India
// VIX) and "Not measured yet" are said ONCE at the top; then one compact card per company that has something of its own
// to say (its main-subject stories, their labels, its extracted filings, its price today), your positions and holdings
// first, then today's ideas, then by how much there is to say; a company with nothing of its own is one name in the
// "Nothing new" line. Words and regrouping of the served read only: no score, prediction or advice is made here.
import {indexEntry} from '@/lib/indices.js';
import {CATEGORY_WORD} from '@/components/ai/news/intel';
import {classEffectRows, classWords, extractedRows, moodLine, partRows, positioningRows, recordTableRows} from './mood-model';

const glance = rows => rows.map(r => ({key: r.key, label: r.label, value: r.value, tone: r.tone, sentence: r.sentence}));
const partOf = (mood, key) => (mood?.parts || []).find(p => p.key === key) || null;
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** A record line that only says the read is not measured yet (said once for the page, not on every card). */
export const unmeasured = rec => Boolean(rec && (rec.measured === false || /^Not measured yet/i.test(String(rec.text || ''))));
/** The one page line for every read not measured against outcomes yet. */
export const NOT_MEASURED_LINE = 'Not measured yet: no mood read here has the stored sessions it needs.';

/** A stock's part that reads the whole market, not the company (the served reason says 'market backdrop'). */
export const isBackdrop = part => Boolean(part) && (part.key === 'breadth' || part.key === 'volatility'
  || /^market backdrop/i.test(String(part.reason || '')));
const backdropWords = reason => String(reason || '').replace(/^market backdrop(, [^:]*)?:\s*/i, '');

/** Your tie to a name: open position, holding, today's idea, or none ('Watch': on the served watch list). */
export const TIE = Object.freeze({position: 'Position', holding: 'Holding', idea: 'Idea', watch: 'Watch'});
const TIE_RANK = {position: 0, holding: 1, idea: 2, watch: 3};
export function tieOf(symbol, mine = {}) {
  if ((mine.positions || []).includes(symbol)) return 'position';
  if ((mine.holdings || []).includes(symbol)) return 'holding';
  if ((mine.ideas || []).includes(symbol)) return 'idea';
  return 'watch';
}

const LEAN = r => (r == null ? 'no reading' : r > 0 ? `leans up (+${r} of 2)` : r < 0 ? `leans down (${r} of 2)` : 'no lean (0 of 2)');
const TONE_ORDER = [['POSITIVE', 'positive'], ['NEGATIVE', 'negative'], ['MIXED', 'mixed'], ['NEUTRAL', 'neutral']];

/** What the stories' own tone labels say ('1 positive, 1 negative'), or that they carry none yet. */
export function toneWords(tone = {}) {
  const said = TONE_ORDER.filter(([k]) => Number(tone[k]) > 0).map(([k, w]) => `${tone[k]} ${w}`);
  return said.length ? said.join(', ') : 'tone not labelled yet';
}

/** One company's own facts from the served read: its main-subject stories, its extracted filings and its price today.
 *  `say` = how much it has to say (stories + extracted facts); 0 = nothing new of its own. */
export function companyFacts(mood, entry = null) {
  const news = partOf(mood, 'news');
  const nf = news?.facts || {};
  const stories = Number(nf.stories) || 0;
  const items = entry?.status === 'OK' ? entry.items || [] : [];
  const classes = Object.entries(nf.by_class || {}).sort((a, b) => b[1] - a[1]).slice(0, 3)
    .map(([k, n]) => `${classWords(k)}${n > 1 ? ` ${n}` : ''}`).join(', ');
  const price = partOf(mood, 'price');
  return {symbol: mood.symbol, stories, items, say: stories + items.length, classes, window: nf.window_hours || 24,
    tone: toneWords(nf.tone), newsLean: news ? LEAN(news.reading) : '', newsSource: news?.source || '', when: news?.read_label || '',
    // a closed market's price is named by its day (the mood's own 'As of the close, Wed 09 Dec'), never as the latest
    price: [price && price.reading != null ? `${price.reason} · ${LEAN(price.reading)}` : price?.reason || '',
      price && mood.market_closed ? mood.as_of_label : ''].filter(Boolean).join(' · '),
    against: (mood.against || []).filter(a => !/breadth|volatility/i.test(a)).join(', ').toLowerCase()};
}

/** The rows of one company's card: what happened, how its own labels lean, its price today, what speaks against. */
export function companyRows(f) {
  const rows = [];
  if (f.stories) {
    rows.push({key: 'what', label: 'What happened', value: `${plural(f.stories, 'story', 'stories')} in ${f.window} h${f.classes ? `: ${f.classes}` : ''}`});
    rows.push({key: 'lean', label: 'Story labels', value: `${f.tone} · ${f.newsLean}`});
    if (f.newsSource) rows.push({key: 'source', label: 'Source', value: `${f.newsSource}${f.when ? `, ${f.when}` : ''}`});
  }
  if (f.price) rows.push({key: 'price', label: 'Latest price', value: f.price});
  if (f.against) rows.push({key: 'against', label: 'Against', value: f.against});
  return rows;
}

/** The backdrop said once: the whole market's breadth and India VIX, as the served stock reads give them. */
function backdropCard(stocks) {
  const from = stocks.find(m => (m.parts || []).some(isBackdrop));
  if (!from) return null;
  const rows = (from.parts || []).filter(isBackdrop).map(p => ({key: p.key, label: p.name, value: backdropWords(p.reason)}));
  return {id: 'backdrop', title: 'Market backdrop', rows, foot: [from.as_of_label, 'the same for every company below'].filter(Boolean).join(' · ')};
}

const newsFlowRows = flow => [...Object.entries(flow.by_category || {}).map(([k, n]) => ({label: CATEGORY_WORD[k] || classWords(k), value: plural(n, 'story', 'stories')})),
  {label: 'Tone', value: toneWords(flow.tone)}];

/** Why the served read has none of your names: the watch list did not answer, or it answered with no names. */
export const namesUnread = watch => (watch === 'UNAVAILABLE'
  ? 'Could not read your names: the watch list did not answer.'
  : 'Could not read your names: the watch list came back empty.');

/** T-4050 reopened (live 19 Nov 2026: 'Not in this read' listed 91 symbols, then 60, most of them today's ideas): the
 *  names the served read does not cover, said so a reader can use it: every stock you hold or trade by name, the
 *  ideas' stocks by name up to UNREAD_IDEAS_NAMED and the rest as a count. */
export const UNREAD_IDEAS_NAMED = 8;
export function unreadWords(unread, mine = {}) {
  const own = new Set([...(mine.positions || []), ...(mine.holdings || [])]);
  const held = unread.filter(s => own.has(s));
  const ideas = unread.filter(s => !own.has(s));
  const more = ideas.length - UNREAD_IDEAS_NAMED;
  return [...held, ...ideas.slice(0, UNREAD_IDEAS_NAMED)].join(', ')
    + (more > 0 ? ` and ${more} more of today’s ideas` : '');
}

/** The cards of the page. `mine` = {positions, holdings, ideas} (the reads other pages already make), for the order. */
export function insightsCards(model, mine = {}) {
  if (!model) return [];
  const stocks = model.stocks || [];
  const extracted = new Map((model.extracted || []).map(e => [e.symbol, e]));
  const cards = [];
  const backdrop = backdropCard(stocks);
  const records = [...(model.indices || []), ...stocks].flatMap(m => [m.record?.label, ...Object.values(m.record?.parts || {})]).filter(Boolean);
  const notMeasured = records.length > 0 && records.some(unmeasured);
  const pageLine = notMeasured ? NOT_MEASURED_LINE : '';
  if (backdrop) cards.push({...backdrop, foot: [backdrop.foot, pageLine].filter(Boolean).join(' · ')});

  const facts = stocks.map(m => ({...companyFacts(m, extracted.get(m.symbol)), tie: tieOf(m.symbol, mine)}));
  const told = facts.filter(f => f.say > 0)
    .sort((a, b) => TIE_RANK[a.tie] - TIE_RANK[b.tie] || b.say - a.say || a.symbol.localeCompare(b.symbol));
  const quiet = facts.filter(f => f.say === 0).sort((a, b) => TIE_RANK[a.tie] - TIE_RANK[b.tie] || a.symbol.localeCompare(b.symbol));
  const read = new Set(stocks.map(m => m.symbol));
  // T-3877: your positions, holdings and today's ideas that the served read does not cover are named, never dropped
  const unread = [...new Set([...(mine.positions || []), ...(mine.holdings || []), ...(mine.ideas || [])])].filter(s => !read.has(s) && !indexEntry(s));
  const failedFacts = (model.extracted || []).filter(e => e.status !== 'OK').length;
  cards.push({id: 'your-names', title: 'Your names', rows: [
    {label: 'Mood read', value: stocks.length ? '' : namesUnread(model.watch_names)},
    {label: 'With news of their own', value: told.length ? told.map(f => f.symbol).join(', ') : stocks.length ? 'none in 24 h' : ''},
    {label: 'Nothing new', value: quiet.length ? `${quiet.length}: ${quiet.map(f => f.symbol).join(', ')}` : ''},
    {label: 'Not in this read', value: unreadWords(unread, mine)},
    {label: 'Extracted filings', value: failedFacts ? `not available for ${plural(failedFacts, 'name', 'names')}` : ''},
  ].filter(r => r.value),
  // T-3877 (17 Nov in session: 'No open position, holding or idea today' beside 8 open legs): an empty served read
  // says it could not read your names (why, when known), never that you hold nothing; the names the other pages read
  // are still listed under "Not in this read"
  na: stocks.length || unread.length ? '' : namesUnread(model.watch_names),
  foot: backdrop ? '' : pageLine});
  for (const f of told) {
    cards.push({id: `name-${f.symbol}`, title: `${f.symbol} · ${TIE[f.tie]}`, rows: companyRows(f),
      facts: extractedRows({items: f.items}),
      provenance: f.items.some(x => x.by === 'AI') ? 'AI: read from stored news, check the link' : undefined});
  }

  for (const mood of model.indices || []) {
    const name = indexEntry(mood.symbol)?.label || mood.symbol;
    const line = moodLine(mood);
    const measured = Object.fromEntries(Object.entries(mood.record?.parts || {}).filter(([, r]) => !unmeasured(r)));
    const label = mood.record?.label;
    cards.push({id: `mood-${mood.symbol}`, title: `${name} mood`, mood, closed: Boolean(mood.market_closed),
      provenance: 'Not yet tested on past data', glance: glance(partRows({...mood, record: {...mood.record, parts: measured}})),
      foot: [line?.when, line?.notThis, line?.against, unmeasured(label) ? '' : label?.text].filter(Boolean).join(' · '),
      detailRows: [...positioningRows(mood), ...classEffectRows(mood), ...(label?.text ? [{label: 'Record', value: label.text}] : []), ...recordTableRows(mood)],
      why: 'Each part reads its own data; the mood is their weighted vote. It never changes an idea.'});
  }
  const flow = model.news_flow;
  cards.push({id: 'news-flow', title: "Today's news flow", rows: flow ? newsFlowRows(flow) : [],
    na: flow ? '' : 'The news store did not answer.',
    foot: flow ? `Stories of the last ${flow.window_hours} hours, ${flow.stories} in all.` : ''});
  return cards;
}

export {classWords};
