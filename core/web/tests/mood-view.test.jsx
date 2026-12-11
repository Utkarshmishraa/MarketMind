// @vitest-environment node
// T-3747: the market mood on screen. Fails on the old code: there was no mood model, News › Insights was a placeholder
// and an idea row had no mood chip. Pins: the underlying a chart or an option belongs to, the one-line words, each part
// in words with its record, the not-enough-data paths, the Insights cards, and that the mood chip on an idea row never
// changes the row's band, status or chips.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {classWords, extractedRows, moodLine, moodSymbol, partRows, positioningRows, recordTableRows} from '../components/mood/mood-model';
import {insightsCards} from '../components/mood/insights-model';
import DeskRows, {DeskRow, rowUnderlying} from '../components/desk/DeskRows';
import MoodLine, {MOOD_NOT_AVAILABLE, MoodBadge} from '../components/mood/MoodLine';
import {MOOD_INDICES_KEY, moodStocksKey} from '../hooks/useMood';
import {screenGuardHits} from '../lib/plain-words';
import {INSIGHTS, NIFTY_MOOD, STOCK_MOOD} from './fixtures/mood-insights.js';

describe('mood model', () => {
  it('finds the underlying of an index name, an option, a future or a stock', () => {
    expect(moodSymbol('NIFTY 50')).toBe('NIFTY');
    expect(moodSymbol('NSE:RELIANCE')).toBe('RELIANCE');
    expect(moodSymbol('NIFTY26N1725200CE')).toBe('NIFTY');
    expect(moodSymbol('BANKNIFTY26NOVFUT')).toBe('BANKNIFTY');
    expect(moodSymbol('')).toBeNull();
  });

  it('says the mood in one line with its parts count and time words', () => {
    const line = moodLine(NIFTY_MOOD);
    expect(line.text).toBe('Market mood: Bearish · 4 of 5 parts');
    expect(line.tone).toBe('info');   // T-3834: never louder than an idea's own evidence
    expect(line.when).toBe('As of the close, Fri 13 Nov');
    expect(line.title).toContain('Information only');
    expect(moodLine(null)).toBeNull();
  });

  it('lists every part in words, a missing part as no data with its reason, and the part record', () => {
    const rows = partRows(NIFTY_MOOD);
    expect(rows.map(r => r.value)).toEqual(['-1 bearish', '-1 bearish', 'Neutral', 'No data', '+1 bullish']);
    expect(rows[0].sentence).toContain('Not measured yet: 12 of the 40 sessions needed.');
    expect(rows[3].sentence).toContain('first hour');
  });

  it('positioning figures name their basis and the IV rank floor', () => {
    const rows = positioningRows(NIFTY_MOOD);
    const by = Object.fromEntries(rows.map(r => [r.label, r.value]));
    expect(by['Put-call ratio (open interest)']).toBe('0.82');
    expect(by['Call wall / put wall']).toBe('25200 / 24800');
    expect(by['Implied volatility rank']).toBe('Not enough data: 4 of 20 sessions stored');
    expect(by['Walls moved since the first read today']).toBe('calls -50, puts 0');
  });

  it('turns stored class names into words', () => {
    expect(classWords('ORDER_WIN')).toBe('order win');
    // T-3954: the news flow's categories in the India filter's words (MACRO is Economy, never 'macro')
    expect(insightsCards(INSIGHTS).find(c => c.id === 'news-flow').rows[1]).toEqual({label: 'Economy', value: '1 story'});
    expect(extractedRows(INSIGHTS.extracted[0])[0].value).toBe('order value 120, customer unknown');
  });

  it('T-3747: the index record by mood label lists each label read with its counts and says edge or no edge; the Insights drawer carries it', () => {
    const table = {point: '10:15', sessions: 52, closed_higher: 28, min_sessions: 40, rows: [
      {label: 'Bullish', sessions: 41, closed_higher: 33, measured: true, edge: true, vs_every_session: 'above',
        text: 'Bullish: NIFTY 50 closed higher on 33 of 41 sessions (every session: 28 of 52).'},
      {label: 'Bearish', sessions: 11, closed_higher: 3, measured: false, edge: false, vs_every_session: null,
        text: 'Not measured yet (11 of the 40 sessions needed). Bearish: NIFTY 50 closed higher on 3 of 11 sessions (every session: 28 of 52).'}]};
    const mood = {...NIFTY_MOOD, record: {...NIFTY_MOOD.record, table}};
    expect(recordTableRows(mood)).toEqual([
      {label: 'Record: Bullish', value: 'Bullish: NIFTY 50 closed higher on 33 of 41 sessions (every session: 28 of 52). An edge: above every session.'},
      {label: 'Record: Bearish', value: table.rows[1].text}]);   // below the floor: no edge word
    expect(recordTableRows({...mood, record: {...mood.record, table: {rows: [{...table.rows[0], edge: false, vs_every_session: 'same'}]}}})[0].value)
      .toMatch(/No edge over every session\.$/);
    expect(recordTableRows(NIFTY_MOOD)).toEqual([]);
    const drawer = insightsCards({...INSIGHTS, indices: [mood]}).find(c => c.id === 'mood-NIFTY').detailRows.map(r => r.label);
    expect(drawer).toEqual(expect.arrayContaining(['Record', 'Record: Bullish', 'Record: Bearish']));
  });

  it('builds the Insights cards: your names, a card per company with news of its own, one per index, news flow; no code on screen', () => {
    const cards = insightsCards(INSIGHTS);
    expect(cards.map(c => c.id)).toEqual(['your-names', 'name-TCS', 'mood-NIFTY', 'news-flow']);
    const nifty = cards.find(c => c.id === 'mood-NIFTY');
    expect(nifty.title).toBe('NIFTY 50 mood');
    // T-4050: 'Not measured yet' is said once for the page; the index's own record is in its drawer
    expect(nifty.foot).not.toContain('Not measured yet');
    expect(nifty.detailRows.find(r => r.label === 'Record').value).toContain('Not measured yet: 3 of the 40');
    expect(cards.find(c => c.id === 'name-TCS').facts[0].value).toBe('order value 120, customer unknown');
    const text = cards.flatMap(c => [c.title, c.foot, ...(c.glance || []).flatMap(g => [g.label, g.value, g.sentence]),
      ...(c.rows || []).flatMap(r => [r.label, r.value]), ...(c.detailRows || []).flatMap(r => [r.label, r.value])]).join(' · ');
    expect(screenGuardHits(text)).toEqual([]);
    expect(insightsCards({indices: [], stocks: [], extracted: [], news_flow: null}).find(c => c.id === 'news-flow').na).toBe('The news store did not answer.');
  });
});

describe('the idea row chip and the batched reads', () => {
  const row = {key: 'idea:1', band: 'act', group: 'stock_option', label: 'TCS 4200 CE', status: 'Ready', numbers: [],
    underlying: 'TCS', chips: [{text: 'Stock option', tone: 'info'}]};
  const html = mood => renderToStaticMarkup(<ul>
    <DeskRow row={row} now={Date.parse('2026-11-16T10:20:00+05:30')} selected={false} onSelect={() => {}} mood={mood} /></ul>);

  it('shows the underlying mood beside the row and never changes its band, status or chips', () => {
    const plain = html(null);
    const withChip = html({...STOCK_MOOD, record: {label: {text: "Measured on 30 sessions"}}});
    expect(html(STOCK_MOOD)).toBe(plain);
    expect(plain).not.toContain('Market mood');
    // T-3812: the row chip says the mood only; what it was read from is in the case's Market mood card
    expect(withChip).toContain('Market mood: Not enough data<');   // T-3828: the mood's record goes with it
    expect(withChip).not.toContain('1 of 6 parts');
    const strip = s => s.replace(/<span data-testid="desk-row-mood">.*?<\/span><\/span>/, '');
    expect(strip(withChip)).toBe(plain);
    expect(withChip).toContain('data-band="act"');
    expect(withChip).toMatch(/data-testid="desk-row-status"[^>]*>Ready</);
    expect(rowUnderlying({case: {chart: {symbol: 'NIFTY26N1725200CE'}}})).toBe('NIFTY');
    expect(html({})).toContain('Market mood: not available');   // a failed read says so on the row
  });

  it('every row of the list reads its mood from ONE batched read (no read per row)', () => {
    const client = new QueryClient();
    client.setQueryData(moodStocksKey(['TCS']), {items: [STOCK_MOOD]});
    const sections = [{id: 'act', title: 'Act now', open: true, rows: [row, {...row, key: 'idea:2'}]}];
    const out = renderToStaticMarkup(<QueryClientProvider client={client}>
      <DeskRows sections={sections} now={Date.parse('2026-11-16T10:20:00+05:30')} selected={null} onSelect={() => {}} /></QueryClientProvider>);
    expect(out).not.toContain("Market mood: Not enough data");
    const reads = client.getQueryCache().getAll().filter(q => String(q.queryKey[1]).startsWith('/api/ideas/mood/stocks'));
    expect(reads.map(q => q.queryKey[2])).toEqual(['TCS']);   // one stocks read for both rows
  });

  it('Home and the Option chain read an index mood from the one indices read; a failed read says not available', () => {
    const client = new QueryClient();
    client.setQueryData(MOOD_INDICES_KEY, {items: [NIFTY_MOOD]});
    const out = renderToStaticMarkup(<QueryClientProvider client={client}><MoodLine symbol="NIFTY 50" /></QueryClientProvider>);
    expect(out).toContain('Market mood: Bearish · 4 of 5 parts');
    expect(out).toContain('As of the close, Fri 13 Nov');
    expect(renderToStaticMarkup(<MoodBadge unavailable />)).toContain(MOOD_NOT_AVAILABLE);
    expect(renderToStaticMarkup(<MoodLine symbol="NIFTY" />)).toBe('');   // a static render without a client draws nothing
  });
});