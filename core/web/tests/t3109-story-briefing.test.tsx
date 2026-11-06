// @vitest-environment node
// T-3109 (owner 6 Nov 2026: "can we use rag and vectordb to build up details around each" story): the briefing in the News
// drawer: every sentence with its report's link and the local model's label, "Only the headline was captured" and nothing else,
// "No briefing yet", earlier stories with dates and links, the price with its data times and never a cause, what it touches
// with your holdings and ideas. Fixture bodies (SIMULATED).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DrawerProvider} from '../components/ui/Drawer';
import {BriefingView, briefingQuery, hasBriefing, NO_BRIEFING_YET, ONLY_HEADLINE, type Briefing, type MineSymbols} from '../components/ai/news/StoryBriefing';
import {mapStory} from '../components/ai/news/model';
import {StoryFull} from '../components/ai/news/NewsBoard';

const none: MineSymbols = {positions: [], holdings: [], ideas: []};
const base: Briefing = {
  key: 'a'.repeat(32), symbols: ['SBIN', 'ITC'], firstReportedAt: '2026-11-05T05:30:00+00:00',
  known: {status: 'READY', label: 'AI summary, local model', provider: 'local', model: 'qwen3:8b', lines: [
    {text: 'The CBI booked the founder.', citations: [{ref: 'R1', publisher: 'Mint', url: 'https://mint.example/1'}, {ref: 'R2', publisher: 'BW', url: 'javascript:alert(1)'}]}]},
  related: {status: 'OK', how: 'meaning', note: null, items: [{id: 'c', title: 'An earlier probe', publisher: 'NDTV', url: 'https://ndtv.example/9', publishedAt: '2026-10-20T05:30:00+00:00'}]},
  price: {status: 'OK', note: 'Price change since the first report, from recorded prices. It does not say the news caused the move.', moves: [
    {symbol: 'SBIN', status: 'OK', start: {price: 900.5, at: '2026-11-05T05:30:00+00:00'}, end: {price: 945, at: '2026-11-05T10:00:00+00:00', kind: 'close'}, pct: 4.94},
    {symbol: 'ITC', status: 'NO_RECORD', start: null, end: null, pct: null}]},
};
const view = (body: Briefing, mine = none, aiHidden = false, older = null as any) => renderToStaticMarkup(
  <QueryClientProvider client={new QueryClient()}><DrawerProvider><BriefingView body={body} mine={mine} aiHidden={aiHidden} older={older} /></DrawerProvider></QueryClientProvider>);

describe('T-3109 story briefing', () => {
  it('every sentence carries its reports as links, and the one outside-link rule holds', () => {
    const html = view(base);
    expect(html).toContain('The CBI booked the founder.');
    expect(html.match(/data-testid="news-briefing-cite"/g)).toHaveLength(1);
    expect(html).toContain('https://mint.example/1');
    expect(html).toContain('BW');
    expect(html).not.toContain('javascript:');
  });
  it('is labelled with the local model and its provider', () => {
    const html = view(base);
    expect(html).toContain('AI summary, local model');
    expect(html).toContain('AI · qwen3:8b · local');
    expect(html).toContain('not advice');
  });
  it('a headline alone says so and writes nothing else for what is known', () => {
    const html = view({...base, known: {status: 'HEADLINE_ONLY', note: ONLY_HEADLINE, lines: []}});
    expect(html).toContain(ONLY_HEADLINE);
    expect(html).not.toContain('news-briefing-line');
    expect(html).not.toContain('AI summary, local model');
  });
  it('no briefing yet is a label, with the older summary while there is one', () => {
    const html = view({...base, known: {status: 'NOT_YET', note: NO_BRIEFING_YET, lines: []}}, none, false, <p>older words</p>);
    expect(html).toContain(NO_BRIEFING_YET);
    expect(html).toContain('older words');
  });
  it('earlier stories have dates and links', () => {
    const html = view(base);
    expect(html).toContain('Earlier related stories');
    expect(html).toContain('https://ndtv.example/9');
    expect(html).toContain('An earlier probe');
    expect(html).toContain('20 Oct');
  });
  it('the price shows its data times, the close by name, and never a cause', () => {
    const html = view(base);
    // T-3115: the shared rupee format (fact-homes: no page-local formatter); it was a local money() with "₹900.5"
    expect(html).toContain('₹900.50');
    expect(html).toContain('₹945.00');
    expect(html).toContain('at the close');
    expect(html).toContain('+4.94%');
    expect(html).toContain('It does not say the news caused the move.');
    expect(html).toContain('no recorded price from before the first report.');
  });
  it('what it touches names the stocks and your holdings, positions and live ideas on them', () => {
    const html = view(base, {positions: ['ITC'], holdings: ['SBIN'], ideas: ['SBIN']});
    expect(html).toContain('Your holding');
    expect(html).toContain('Live idea');
    expect(html).toContain('Your position');
    const plain = view(base);
    expect(plain).not.toContain('Your holding');
    expect(plain).toContain('SBIN');
  });
  it('the demo switch leaves the AI-written part out, the facts stay', () => {
    const html = view(base, none, true);
    expect(html).not.toContain('The CBI booked');
    expect(html).not.toContain('AI summary');
    expect(html).toContain('Price since the first report');
  });
  it('only a dedup key has a briefing, and a missing one is asked for a bounded while', () => {
    expect(hasBriefing('a'.repeat(32))).toBe(true);
    expect(hasBriefing('raw-123')).toBe(false);
    expect(hasBriefing(null)).toBe(false);
    const query = briefingQuery('a'.repeat(32));
    const asked = (status: string, n: number) => query.refetchInterval({state: {data: {...base, known: {status, lines: []}}, dataUpdateCount: n}});
    expect(asked('NOT_YET', 1)).toBeGreaterThan(0);
    expect(asked('NOT_YET', 99)).toBe(false);
    expect(asked('READY', 1)).toBe(false);
  });
  it('without a briefing asked for, StoryFull stays as it was and shows its older summary', () => {
    const story = mapStory({id: 'a'.repeat(32), title: 'T', url: 'https://x.test/1', publishedAt: '2026-11-05T05:00:00Z', tickers: [],
      aiPreview: {status: 'SUMMARISED', summary: 'Older words.', provider: 'local', model: 'qwen3:8b'}} as any, Date.parse('2026-11-05T06:00:00Z'));
    expect(story.id).toBe('a'.repeat(32));
    expect(renderToStaticMarkup(<DrawerProvider><StoryFull story={story} /></DrawerProvider>)).toContain('Older words.');
  });
});
