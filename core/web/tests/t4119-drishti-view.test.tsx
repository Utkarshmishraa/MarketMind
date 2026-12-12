// @vitest-environment node
// T-4119 (owner 19 Nov 2026): News › Drishti, every Drishti measure in one place. The presenter's plain words on a
// SIMULATED fixture of ai's view (label shares, by label with random days, the fit, freshness, per company, newest
// items with every company named), the state of an empty or unreachable view, the sample warning and the label line on
// the cards, the read on open and on focus (never a poll), the tab. Failed on the old code: none of these existed.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DrawerProvider} from '../components/ui/Drawer';
import {drishtiCards} from '../components/news/DrishtiView';
import {categoryRows, fitRows, fitTiles, freshnessRows, itemRows, kpiList, labelRows, LABEL_LINE, moodOf, nameRows, noteLines, recordRows, ret, retCell,
  sampleLine, shareRows, viewState} from '../components/news/drishti-view';
import {BODY} from './fixtures/drishti-body';
import {drishtiQueryOptions} from '../hooks/useDrishtiIntel';
import {pageTabs} from '../components/shell/nav';

describe('T-4119 the Drishti view in plain words', () => {
  it('says the label shares, the sample warning and the label line', () => {
    expect(shareRows(BODY)).toEqual([{label: 'Positive', value: '50% (2)'}, {label: 'Negative', value: '25% (1)'},
      {label: 'Neutral', value: '25% (1)'}, {label: 'Items', value: '4'}]);
    expect(sampleLine(BODY)).toEqual({small: true, text: 'Only 4 scored items: too few to judge; at least 30 are needed'});
    expect(LABEL_LINE).toBe('Provider label, context not a signal');
    expect(ret(0.0123)).toBe('▲ +1.23%');
    expect(ret(-0.004)).toBe('▼ −0.40%');
    expect(ret(null)).toBe('—');
  });

  it('puts each label beside the same names on random days, and says the fit with its sample', () => {
    const [pos, neg, neu] = labelRows(BODY, 'next_1');
    expect(pos.value).toBe('mean ▲ +1.23% · median ▲ +1.23% · hit 100% · n 2 · random days ▼ −0.10% (n 2)');
    expect(neg.value).toContain('hit 100%');
    expect(neu.value).toContain('up 100%');   // neutral has no direction: the share of ups
    expect(labelRows(BODY, 'next_3')[1].value).toBe('no scored items');
    expect(fitRows(BODY)).toEqual([
      {label: 'Next session', value: 'slope +0.81% per label step · t 2.35 · R² 0.432 · n 4'},
      {label: 'Next 3 sessions', value: 'not enough items (n 1)'}]);
  });

  it('says freshness and that the view costs nothing', () => {
    const rows = Object.fromEntries(freshnessRows(BODY).map((r) => [r.label, r.value]));
    expect(rows['Newest item']).toBe('18 Nov, 11:00 IST');
    expect(rows['Last checked']).toBe('never (saved answers only)');
    expect(rows['Live reads']).toBe('Off');
    expect(rows['Cost of this view']).toBe('0 credits');
  });

  it('lists every company an item names and says why a return is missing', () => {
    const [row] = itemRows(BODY);
    expect(row.companies).toBe('INFY, TCS, NOTLISTED (named)');
    expect(row.next1).toBe('INFY ▲ +1.23% · TCS No recorded price yet');
    expect(row.next3).toBe('INFY Not closed yet · TCS ▼ −0.20%');
    expect(retCell({value: null, state: 'UNVERIFIED', reason: null})).toBe('Session not verified');
    expect(nameRows(BODY)[0]).toMatchObject({symbol: 'INFY', positive: '1 · 50%', next1: '▲ +0.40% (n 2)', next3: 'no scored items'});
    expect(noteLines(BODY)).toEqual(['1 company return is not closed yet']);
  });

  it('tells an empty store and an unreachable AI service apart', () => {
    expect(viewState(BODY).id).toBe('ok');
    expect(viewState({...BODY, status: 'EMPTY'}).id).toBe('empty');
    const off = viewState({store_status: 'UNAVAILABLE', reason: 'The AI service is off'});
    expect(off).toEqual({id: 'unavailable', text: 'Drishti view not available · The AI service is off'});
    expect(viewState({store_status: 'UNAVAILABLE', reason: 'The AI service is not configured on this machine (no client token)'}).text)
      .toBe('Drishti view not available · AI is off, so the news store was not read');
    expect(viewState(null).id).toBe('unavailable');
  });

  // Owner 19 Nov 2026 ("a black and white theme without proper layouting and displaying details"; fails on the old page:
  // plain key-value cards with no tone and a 7,000 px list card): the key figures are tiles with a tone edge, the record
  // of each label is one table with the price direction in colour, the lists are paged rows, nothing is a raw dump.
  it('the strip has the label shares with their tones, the reads scored, the newest story and the provider reads', () => {
    const kpis = kpiList(BODY);
    expect(kpis.map((k) => [k.id, k.value, k.state])).toEqual([['drishti-positive', '50%', 'ok'], ['drishti-negative', '25%', 'crit'],
      ['drishti-neutral', '25%', 'info'], ['drishti-scored', '4', 'act'], ['drishti-newest', '18 Nov', 'info'], ['drishti-reads', 'Off', 'info']]);
    expect(kpis[0].change).toBe('2 of 4');
    expect(kpis[3].change).toBe('too few to judge');
    expect(kpis.every((k) => (k.value || '').length <= 10)).toBe(true);
    const calm = kpiList({...BODY, sample: {...BODY.sample!, small: false, warning: null}});
    expect(calm[3]).toMatchObject({state: 'ok', change: 'next session'});
    expect(kpiList({...BODY, sentiment: undefined})[0]).toMatchObject({value: null, reason: 'No stories stored in this window'});
  });

  it('the record of each label: the move against the market in its direction tone, the hit rate, the random days and the gap', () => {
    const [pos, neg, neu] = recordRows(BODY);
    expect(pos).toMatchObject({word: 'Positive', tone: 'ok', hit: '100%', reads: '2', next1: {text: '▲ +1.23%', tone: 'up'},
      random: {text: '▼ −0.10%', tone: 'down'}, edge: '▲ +1.33% over random days', next3: {text: '▲ +2.00%', tone: 'up'}});
    expect(neg).toMatchObject({tone: 'crit', next1: {text: '▼ −0.40%', tone: 'down'}, next3: {text: 'no scored items', tone: 'info'}});
    expect(neu).toMatchObject({tone: 'info', hit: 'up 100%'});
    expect(recordRows({...BODY, by_sentiment: undefined})).toEqual([]);
    expect(fitTiles(BODY)).toEqual([
      {key: 'next_1', label: 'Next session', value: '+0.81%', unit: 'per label step', foot: 'Clear link · explains 43.2% of the moves · 4 reads', tone: 'calm'},
      {key: 'next_3', label: 'Next 3 sessions', value: null, unit: '', foot: 'not enough items (n 1)', tone: 'calm'}]);
    // T-4312: t 2.84 with R² 0.024 over 332 reads is a weak link, said in plain words (no 't' and 'R²' on the tile)
    const weak = fitTiles({...BODY, regression: {next_1: {n: 332, slope: 0.002, t: 2.84, r2: 0.024}, next_3: {n: 1, slope: null, t: null, r2: null}}} as any);
    expect(weak[0].foot).toBe('Weak · explains 2.4% of the moves · 332 reads');
  });

  // T-4119 (owner 19 Nov 2026: do the labels predict moves, and which kinds of story carry information): each label says what
  // the record concludes with its 95% range, a stretch of too few sessions is never called a result, and every provider
  // category has its own signed row (a positive label followed by a rise is above zero).
  it('each label says what the record concludes, with the 95% range of its next-session move', () => {
    const [pos, neg, neu] = recordRows(BODY);
    expect(pos).toMatchObject({verdict: 'Too few to judge', verdictTone: 'act', interval: '▼ −0.10% to ▲ +2.56%'});
    expect(neg).toMatchObject({verdict: 'Too few to judge', interval: '—'});
    expect(neu).toMatchObject({verdict: 'No direction to judge', verdictTone: 'info'});
    const edge = {...BODY, record: {...BODY.record!, positive: {...BODY.record!.positive!, next_1: {state: 'EDGE' as const, word: 'measured edge', n: 80, sessions: 25}}}};
    expect(recordRows(edge)[0]).toMatchObject({verdict: 'Measured edge', verdictTone: 'ok'});
    expect(recordRows({...BODY, record: undefined})[0]).toMatchObject({verdict: 'Not judged yet', verdictTone: 'info'});
  });

  it('enough stories over too few sessions is "too early to judge", never a result', () => {
    const early = {...BODY, sample: {...BODY.sample!, small: false, warning: null, scored_next_1: 332, sessions: 6}};
    expect(sampleLine(early)).toEqual({small: true, text: '332 scored items over only 6 sessions: too early to judge; at least 20 are needed'});
    expect(drishtiCards(early)[0].urgency).toBe('watch');
    const enough = {...BODY, sample: {...BODY.sample!, small: false, warning: null, scored_next_1: 332, sessions: 25}};
    expect(sampleLine(enough)).toEqual({small: false, text: '332 scored items (next session)'});
  });

  it('the research table has one signed row per provider category with its labels, reads, hit rate, range and verdict', () => {
    const [fin, none] = categoryRows(BODY);
    expect(fin).toMatchObject({category: 'Financial Performance', stories: 3, labels: '2 positive · 1 negative · 0 neutral', reads: '2',
      next1: {text: '▲ +0.42%', tone: 'up'}, next3: {text: 'no scored items', tone: 'info'}, hit: '100%', interval: '▼ −0.20% to ▲ +1.04%',
      verdict: 'Too few to judge', verdictTone: 'act'});
    expect(none).toMatchObject({category: 'Not recorded', reads: '0', hit: '—', interval: '—'});
    expect(categoryRows({...BODY, by_category: undefined})).toEqual([]);
  });

  it('a company shows the label most of its stories carry, with its share', () => {
    expect(moodOf({positive: 8, negative: 0, neutral: 6}, {positive: 8 / 14, negative: 0, neutral: 6 / 14})).toEqual({word: 'Mostly positive 57%', tone: 'ok'});
    expect(moodOf({positive: 1, negative: 1, neutral: 0}, {positive: 0.5, negative: 0.5, neutral: 0})).toEqual({word: 'Mixed', tone: 'info'});
    expect(nameRows(BODY).map((r) => [r.symbol, r.mood.word, r.tone1])).toEqual([['INFY', 'Mixed', 'up'], ['TCS', 'Mostly positive 67%', 'down']]);
    const [row] = itemRows(BODY);
    expect(row).toMatchObject({sentimentTone: 'ok', time: '18 Nov, 11:00'});
    expect(row.effects).toEqual([{symbol: 'INFY', next1: '▲ +1.23%', next3: 'Not closed yet', tone1: 'up'},
      {symbol: 'TCS', next1: 'No recorded price yet', next3: '▼ −0.20%', tone1: 'info'}]);
  });

  it('draws the cards: the record table with the sample chip and the label line, the fit tiles, paged lists, freshness', () => {
    const cards = drishtiCards(BODY);
    expect(cards.map((c) => c.id)).toEqual(['drishti-record', 'drishti-categories', 'drishti-fit', 'drishti-names', 'drishti-items', 'drishti-freshness']);
    expect(cards[0].urgency).toBe('watch');   // too few scored stories to judge: the card says Watch in the one urgency words
    expect(drishtiCards({...BODY, sample: {...BODY.sample!, small: false, warning: null, sessions: 25}})[0].urgency).toBe('info');
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><DrawerProvider>
      {cards.map((c) => <div key={c.id}>{c.chip}{c.body}{c.footer}</div>)}</DrawerProvider></QueryClientProvider>);
    expect(html).toContain('too few to judge');
    expect(html).toContain('Provider label, context not a signal.');
    expect(cards[1].title).toBe('Which kinds of story carry information');   // the research table by provider category
    expect(html).toContain('Financial Performance');
    expect(html).toContain('Too few to judge');                          // the record's own word for each label
    expect(html).toContain('SIMULATED Infosys wins a large deal');
    expect(html).toMatch(/class="ui-chip" data-tone="ok"[^>]*>Positive</);   // a label's chip is green
    expect(html).toMatch(/class="ui-tone [^"]*" data-tone="up"[^>]*>▲ \+1\.23%/);   // the move in its direction colour
    expect(html).toContain('data-tile="next_1"');
    expect(html).not.toMatch(/T-\d{3,}/);   // no ticket codes on screen
    // the lists are paged by the shared table (never one 7,000 px card): a page size is set on both
    const src = readFileSync(path.join(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'), 'components/news/DrishtiView.tsx'), 'utf8');
    expect(src.match(/pageSize=\{\d+\}/g)).toHaveLength(2);
    expect(src).not.toMatch(/scroll: true/);
  });

  it('an empty window and a window with nothing scored give plain reasons, never a blank card', () => {
    const empty = drishtiCards({...BODY, per_name: [], items: [], regression: undefined, by_sentiment: undefined, by_category: undefined, freshness: undefined});
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><DrawerProvider>
      {empty.map((c) => <div key={c.id}>{c.body}</div>)}</DrawerProvider></QueryClientProvider>);
    for (const reason of ['no story carries a provider category yet', 'no label has a scored story in this window yet', 'not enough scored stories for a fit yet',
      'no company is named in a stored story yet', 'no Drishti story is stored yet', 'no read of the provider is recorded']) expect(html).toContain(reason);
  });

  it('reads on open and on tab focus, never on a timer, and is a section of the one News page', () => {
    const q = drishtiQueryOptions(30);
    expect(q.refetchInterval).toBe(false);
    expect(q.refetchOnWindowFocus).toBe(true);
    expect(q.queryKey).toEqual(['broker', '/api/broker/news/drishti/intelligence', 30]);
    expect(pageTabs('/news', '?tab=drishti')).toEqual([]);   // owner 12 Dec 2026: News has no tabs
  });
});
