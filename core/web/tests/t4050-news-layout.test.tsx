// T-4050 / T-4056 / T-4030 step two (owner 17 Nov 2026, News: 'hole in UI', 'few cards just appeared after long time',
// 'entire data is on right side and feels the hole on left side the moment we scroll'; Insights: '71 companies details
// and news but what to make out of that news is not making any sense', the market backdrop repeated under every
// company). Live look at 1920 px (build be5f25bf): the left column ended at 440 px under 'Your trades and holdings'
// while Companies (1,273 px) and Other market news (1,091 px) ran on; Today's ideas arrived about 1 s after the first
// cards and every card below changed column; a section with no story was left out, so a filter changed the card set.
// Behaviour only, on mocked data with a fixed clock; layout values from layout.json. Fails on the old code: no elastic
// levelling (the 830 px hole stays), sections left out, the board drew cards before your names were read, a new key
// emptied the read, Insights repeated the backdrop under every company, listed names with nothing of their own and
// knew nothing of your holdings.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryObserver} from '@tanstack/react-query';
import {LAYOUT} from '../lib/ui-layout.js';
import {levelColumns, placeCards} from '../lib/ui-core/breakpoint';
import {mapStory} from '../components/news/model';
import {groupBySymbol, holdingLines} from '../components/news/priority';
import {newsCardPlan, worldCardPlan} from '../components/news/news-screens';
import {firstAnswerStatus, keptNewsQuery, toCard} from '../components/news/NewsBoard';
import {UPDATING_WORD} from '../components/ui/Updating';
import {MarkLegend} from '../components/news/NewsIntel';
import {insightsCards, NOT_MEASURED_LINE} from '../components/mood/insights-model';

const GAP = LAYOUT.gap;
const RULES = LAYOUT.grid;
const NOW = Date.parse('2026-11-17T10:00:00Z');
const story = (id: string, title: string, tickers: string[], extra: Record<string, unknown> = {}) =>
  mapStory({id, title, url: `https://x.test/${id}`, publishedAt: '2026-11-17T09:00:00Z', tickers, region: 'IN', ...extra} as any, NOW);

describe('the grid: list cards are elastic so the columns end together (layout.json grid._bodyMinVh)', () => {
  // News › India at 1920 x 900 (measured 17 Nov), the page's card set: Your trades and holdings (a 410 px list), Today's
  // ideas (336), Economy (54), Regulator, Global (no story: an 84 px line), Companies (a 1,243 px list), Filings (a line),
  // Other market news (a 1,061 px list), Other stocks (368); a card head is 30 px
  const VH = 900, HEAD = 30;
  const lists: (number | null)[] = [410, 336, 54, null, null, 1243, null, 1061, 368];
  const own = [0, 0, 0, 84, 84, 0, 84, 0, 0];
  const heights = lists.map((l, i) => (l === null ? own[i] : HEAD + Math.min(l, VH * RULES.bodyMaxVh / 100)));
  const elastic = lists.map((l) => (l === null ? null : {min: HEAD + Math.min(l, VH * RULES.bodyMinVh / 100), max: HEAD + l}));
  const ends = (places: {col: number; top: number; w: number; h?: number}[], hs: number[]) =>
    places.reduce((e, p, i) => { e[p.col] = Math.max(e[p.col], p.top + (p.h ?? hs[i]) + GAP); return e; }, [0, 0, 0, 0]);
  const tops = (places: {col: number; top: number}[]) => [0, 1, 2, 3].map((k) => places.findIndex((p) => p.col === k && p.top === 0));

  it('the old levelling left one column hundreds of px short; the elastic one ends every column within fillMax', () => {
    const placed = placeCards(heights, heights.map(() => 1), 4, GAP, RULES).places;
    const old = levelColumns(placed, heights, 4, GAP, {fillMax: RULES.fillMax, move: false});   // the reading-order placement alone (the best fit, T-4229, has its own test)
    expect(Math.max(...old.ends) - Math.min(...old.ends)).toBeGreaterThan(300);
    const now = levelColumns(placed, heights, 4, GAP, {fillMax: RULES.fillMax, elastic});
    const e = ends(now.places, heights);
    expect(Math.max(...e) - Math.min(...e)).toBeLessThanOrEqual(RULES.fillMax);
    expect(tops(now.places)).toEqual(tops(placed));   // the top row keeps the reading order
    now.places.forEach((p, i) => {
      if (elastic[i]) { expect(p.h).toBeGreaterThanOrEqual(elastic[i]!.min); expect(p.h).toBeLessThanOrEqual(elastic[i]!.max); }
      else expect(p.h).toBe(heights[i]);   // a card that is not a list keeps its own height
    });
  });

  it('random pages: no overlap, every elastic card inside its band, the columns never end further apart', () => {
    let s = 7;
    const r = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
    for (const cols of [2, 3, 4]) {
      for (let run = 0; run < 80; run += 1) {
        const n = 1 + Math.floor(r() * 10);
        const hs = Array.from({length: n}, () => 60 + Math.round(r() * 700));
        const el = hs.map((h) => (r() < 0.5 ? {min: Math.round(h * 0.5), max: h + Math.round(r() * 900)} : null));
        const wants = hs.map(() => (r() < 0.15 ? 2 : 1));
        const placed = placeCards(hs, wants, cols, GAP, RULES).places;
        const before = levelColumns(placed, hs, cols, GAP, {fillMax: RULES.fillMax, move: false});   // the reading-order placement (T-4229's best fit is tested in t4229)
        const {places} = levelColumns(placed, hs, cols, GAP, {fillMax: RULES.fillMax, elastic: el});
        places.forEach((p, i) => {
          const h = p.h as number;
          if (el[i]) { expect(h).toBeGreaterThanOrEqual(Math.min(hs[i], el[i]!.min)); expect(h).toBeLessThanOrEqual(Math.max(hs[i], el[i]!.max)); }
          places.forEach((q, j) => {
            if (j <= i || q.col >= p.col + p.w || p.col >= q.col + q.w) return;
            const apart = q.top >= p.top + h + GAP - 0.5 || p.top >= q.top + (q.h as number) + GAP - 0.5;
            expect(apart).toBe(true);
          });
        });
        // the columns never end further apart than without the elastic rule (before its fill)
        const endsOf = (ps: {col: number; top: number; w: number}[], h: (i: number) => number) => {
          const e: number[] = new Array(cols).fill(-1);
          ps.forEach((p, i) => { for (let k = p.col; k < p.col + p.w; k += 1) e[k] = Math.max(e[k], p.top + h(i)); });
          const used = e.filter((x) => x >= 0);
          return Math.max(...used) - Math.min(...used);
        };
        expect(endsOf(places, (i) => places[i].h as number)).toBeLessThanOrEqual(endsOf(before.places, (i) => hs[i]) + 0.5);
      }
    }
  });
});

describe('News: the same cards in the same places for every answer and every choice (T-4056)', () => {
  const list = [story('a', 'Reliance new unit', ['RELIANCE']), story('b', 'Rates held', [], {marks: {category: 'MACRO', classified: 'CLASSIFIED'}}),
    story('c', 'SBI note', ['SBIN']), story('d', 'Tata recall', ['TATAMOTORS'])];
  const mine = {positions: ['RELIANCE'], ideas: ['TATAMOTORS']};
  const ok = {status: 'ok' as const, loaded: 4, matching: 4};
  const ids = (plan: {id: string}[]) => plan.map((p) => p.id);

  it('a full answer, an answer with nothing of yours and a search that matches nothing keep one card list and order', () => {
    const full = ids(newsCardPlan(groupBySymbol(list, mine), ok));
    expect(full).toEqual(['mine', 'watch', 'market-economy', 'market-regulator', 'market-global', 'market-companies', 'market-filings', 'market', 'other']);
    expect(ids(newsCardPlan(groupBySymbol(list, {}), ok))).toEqual(full);
    const none = newsCardPlan(groupBySymbol([], mine), {...ok, matching: 0, narrowed: true});
    expect(ids(none)).toEqual(full);
    expect(none.find((p) => p.id === 'market-economy')?.line).toBe('Nothing here matches these filters.');
    expect(ids(worldCardPlan([], {...ok, matching: 0}))).toEqual(ids(worldCardPlan([story('w', 'Fed holds', [], {region: 'US'})], ok)));
  });

  it('a new window, filter or search keeps the last answer on screen until the new one is in, and the card says Updating', async () => {
    const client = new QueryClient();
    let answer: (v: unknown) => void = () => {};
    const params = (windowHours: number) => ({...keptNewsQuery({windowHours, region: 'IN'}), refetchInterval: false as const,
      queryFn: () => new Promise((res) => { answer = res; })});
    const observer = new QueryObserver(client, params(72) as any);
    const stop = observer.subscribe(() => {});
    answer({items: [{id: '72h'}]});
    await new Promise((r) => setTimeout(r, 0));
    observer.setOptions(params(168) as any);
    const during = observer.getCurrentResult();
    expect(during.data).toEqual({items: [{id: '72h'}]});
    expect(during.isPlaceholderData).toBe(true);
    stop();
    const card = toCard({id: 'market', title: 'Other market news · 1', urgency: 'info', count: 1, stories: [story('x', 'Old answer', [])]}, NOW, [], null, true);
    expect(renderToStaticMarkup(<>{card.chip}</>)).toContain(UPDATING_WORD);
  });

  it('the first answer waits for your names, so no card pops in late and pushes the others (World waits for the feed only)', () => {
    expect(firstAnswerStatus({feedPending: false, feedError: false, minePending: true})).toBe('loading');
    expect(firstAnswerStatus({feedPending: false, feedError: false, heldPending: true})).toBe('loading');
    expect(firstAnswerStatus({feedPending: false, feedError: false})).toBe('ok');
    expect(firstAnswerStatus({feedPending: false, feedError: false, world: true, minePending: true})).toBe('ok');
    expect(firstAnswerStatus({feedPending: true, feedError: true})).toBe('error');
  });

  it('list cards grow, no scroll inside the card (owner 12 Dec 2026); a card with nothing is calm', () => {
    const plan = newsCardPlan(groupBySymbol(list, mine), ok);
    const cards = plan.map((p) => toCard(p, NOW));
    expect(cards.find((c) => c.id === 'market-companies')).toMatchObject({scroll: false, calm: true});
    expect(cards.find((c) => c.id === 'market-economy')).toMatchObject({scroll: false, calm: false});
  });

  it('T-3945: a search keeps your stock in Your trades and holdings with the matching story count', () => {
    const held = [story('h1', 'Crude Oil Prices Ease', ['NIFTY']), story('h2', 'Bank results', ['NIFTY'])];
    const rows = holdingLines(held.filter((s) => s.title.toLowerCase().includes('oil')), {positions: ['NIFTY']}, 'ok');
    expect(rows[0]).toMatchObject({symbol: 'NIFTY'});
    expect(rows[0].stories).toHaveLength(1);
  });

  it('T-3968: the legend draws each mark beside its own meaning', () => {
    const html = renderToStaticMarkup(<MarkLegend />);
    expect(html).toMatch(/<dt[^>]*>Holding<\/dt><dd[^>]*>You hold this stock/);
  });
});

describe('News › Insights says something a trader can use (T-4050, T-3954)', () => {
  const backdrop = [
    {key: 'breadth', name: 'Breadth', reading: 0, reason: "market backdrop, whole F&O market: 70 up, 33 down of 104; 37.5 % above the day's average price"},
    {key: 'volatility', name: 'Volatility', reading: 0, reason: 'market backdrop: India VIX 15.52, falling 1.02 % today'}];
  const rec = {label: {text: 'Not measured yet: no stored session.', measured: false}, parts: {breadth: {text: 'Not measured yet: 0 of the 40 sessions needed.', measured: false}}};
  const stock = (symbol: string, stories: number, extra: Record<string, unknown> = {}) => ({symbol, kind: 'stock', label: 'Quiet', as_of_label: 'As of the close, Tue 17 Nov', record: rec,
    parts: [...backdrop, {key: 'news', name: 'News flow', reading: 0, reason: stories ? `${stories} stories` : 'no main-subject story in the last 24 hours', source: 'AI news store',
      read_label: 'as of the close', facts: {stories, by_class: stories ? {SHAREHOLDING: stories} : {}, tone: {POSITIVE: 0, NEGATIVE: 0, UNKNOWN: stories}, window_hours: 24}},
    {key: 'price', name: 'Price today', reading: -2, reason: "-1.91 % from the open, below the day's average price"}], ...extra});
  const model = {indices: [], extracted: [], news_flow: {stories: 3, window_hours: 24, by_category: {COMPANY: 2, UNKNOWN: 1}, tone: {}},
    stocks: [stock('360ONE', 0), stock('BSE', 2), stock('SBIN', 1), stock('ALKEM', 0)], watch_names: 'OK'};
  const mine = {holdings: ['SBIN', 'RECLTD'], positions: ['NIFTY'], ideas: ['360ONE', 'BSE', 'ALKEM']};
  const text = (cards: any[]) => cards.flatMap((c) => [c.title, c.foot, ...(c.rows || []).flatMap((r: any) => [r.label, r.value])]).join(' | ');

  it('the market backdrop and "Not measured yet" are said once for the page, never under a company', () => {
    const cards = insightsCards(model, mine);
    const all = text(cards);
    expect(all.split('India VIX 15.52').length - 1).toBe(1);
    expect(all.split('70 up, 33 down').length - 1).toBe(1);
    expect(all.split(NOT_MEASURED_LINE).length - 1).toBe(1);
    expect(all).not.toContain('0 of the 40 sessions needed');
    expect(cards[0].id).toBe('backdrop');
    for (const c of cards.filter((x) => x.id.startsWith('name-'))) expect(text([c])).not.toMatch(/Breadth|Volatility|VIX/);
  });

  it('a name with nothing of its own is not a card (one "Nothing new" line with a count); your holdings come first', () => {
    const cards = insightsCards(model, mine);
    expect(cards.filter((c) => c.id.startsWith('name-')).map((c) => c.id)).toEqual(['name-SBIN', 'name-BSE']);
    expect(cards.find((c) => c.id === 'name-SBIN')?.title).toBe('SBIN · Holding');
    const names = Object.fromEntries((cards.find((c) => c.id === 'your-names')?.rows || []).map((r: any) => [r.label, r.value]));
    expect(names['Nothing new']).toBe('2: 360ONE, ALKEM');
    expect(names['Not in this read']).toBe('RECLTD');   // a holding the served read does not cover is named, never dropped
    const bse = Object.fromEntries((cards.find((c) => c.id === 'name-BSE')?.rows || []).map((r: any) => [r.label, r.value]));
    expect(bse['What happened']).toBe('2 stories in 24 h: shareholding 2');
    expect(bse['Story labels']).toBe('tone not labelled yet · no lean (0 of 2)');
    expect(bse['Latest price']).toBe("-1.91 % from the open, below the day's average price · leans down (-2 of 2)");
  });

  it('the news flow uses the India filter words', () => {
    const rows = insightsCards(model, mine).find((c) => c.id === 'news-flow')?.rows || [];
    expect(rows.map((r: any) => r.label)).toEqual(['Company', 'Not classified', 'Tone']);
  });
});
