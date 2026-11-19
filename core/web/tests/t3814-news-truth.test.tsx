// @vitest-environment node
// T-3814 (owner 17 Nov 2026: "verify content on ui many places still its wierd wording and data seems incorrect"): the
// News page says which sources failed and what that costs, every row chip says what it means, a news wire's routing
// slug is not shown as words, and a symbol with 87 stories opens on the few that matter. Fails on the old code: "2 failed"
// with no kind, chips with no meaning, "CANADA-FOREX/:CANADA FX DEBT-" in the text, every story in one long drawer.
// Fixture stories and feed answers are SIMULATED in the server's shape (the failure names are the live 17 Nov ones);
// fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DrawerProvider} from '../components/ui/Drawer';
import {failedSources, failureCounts, mapStory, unwire} from '../components/ai/news/model';
import {leadStories} from '../components/ai/news/priority';
import {newsKpis} from '../components/ai/news/news-screens';
import {CHIP_MEANING, chipTitle, MarkLegend} from '../components/ai/news/NewsIntel';
import {NewsToolbar, SymbolDetail, symbolChips} from '../components/ai/news/NewsBoard';

const NOW = Date.parse('2026-11-17T03:00:00Z');
const story = (id: string, title: string, extra: Record<string, unknown> = {}, at = '2026-11-17T02:00:00Z') =>
  mapStory({id, title, url: `https://x.test/${id}`, publishedAt: at, tickers: [], region: 'IN', ...extra} as any, NOW);

describe('the Feed tile and drawer name what failed and what it costs', () => {
  const ingestion = {sourceCount: 24, errors: [
    {source: 'Google India Feed 003', error: 'HTTP Error 429: Too Many Requests'},
    {source: 'Google Global Feed 024', error: 'HTTP Error 429: Too Many Requests'},
    {source: 'NSE board meetings', error: 'Official source returned XML with no RSS items'},
  ], sources: [{name: 'NSE board meetings', tier: 'OFFICIAL', lastOkAt: '2026-11-17T02:45:00Z'}]};
  it('counts the failures by kind on the tile\'s hover', () => {
    const feed = newsKpis([{fetchedAt: '2026-11-17T02:59:00Z', ingestion, items: []} as any],
      {stories: [], view: {mine: [], watch: [], other: [], market: []}, now: NOW}).find((k) => k.id === 'feed');
    // old: "3 failed" and nothing more; T-4218: the hover names the feeds
    expect(feed).toMatchObject({value: 'Partial', change: '3 failed', reason: 'Failed: Google India Feed 003, Google Global Feed 024, NSE board meetings (2 Google searches · 1 official) · open for each source and what it costs'});
  });
  it('says why in plain words, since when, and what the reader misses', () => {
    const [google, , nse] = failedSources(ingestion, '2026-11-17T02:59:00Z');
    expect(google).toMatchObject({kind: 'google', why: 'refused for asking too often; asked again on the next read'});
    expect(google.missing).toContain('also come from the outlets’ own feeds');
    expect(nse).toMatchObject({kind: 'official', why: 'answered with an empty list', since: '2026-11-17T02:45:00Z'});
    expect(nse.missing).toContain('New filings');
    expect(failureCounts([])).toBe('');
  });
});

describe('every row chip says what it means', () => {
  it('the legend lists each chip; "Corrected" is a correction of the story, not of our reading', () => {
    const html = renderToStaticMarkup(<MarkLegend />);
    for (const [word] of Object.values(CHIP_MEANING)) expect(html).toContain(word);
    expect(CHIP_MEANING.corrected[1]).toContain('Not a fix of our reading');
    expect(renderToStaticMarkup(<NewsToolbar windowHours={72} onWindow={() => {}} search="" onSearch={() => {}} linkedOnly={false}
      onLinked={() => {}} count="1 shown" onRefresh={() => {}} refreshing={false} refreshDisabled={false} onMore={() => {}} moreLabel=""
      moreDisabled={false} error="" />)).toContain('data-testid="news-mark-legend"');
  });
  it('a row\'s chips carry their meaning on hover', () => {
    const top = story('h', 'SBI raises rates', {marks: {severity: 'HIGH', official: true, classified: 'CLASSIFIED'}, tickers: ['SBIN']});
    const chips = symbolChips({symbol: 'SBIN', tie: 'holding', ties: ['holding'], why: 'You hold SBIN', india: true, move: {pct: null, text: ''},
      stories: [top], newestAt: top.publishedAt} as any);
    expect(chips.map((c) => c.title)).toEqual([chipTitle('holding'), chipTitle('high'), chipTitle('official'), chipTitle('india')]);
  });
});

describe('words a reader can read', () => {
  it('drops a wire\'s routing slug, keeps ordinary text', () => {
    expect(unwire('CANADA-FOREX/:CANADA FX DEBT-Canadian dollar hits a two-week high')).toBe('Canadian dollar hits a two-week high');
    expect(story('w', 'USA-STOCKS/: Wall Street opens higher').title).toBe('Wall Street opens higher');
    expect(unwire('Sensex today | Stock Market Live Updates: Stock to buy today: CAMS')).toBe('Sensex today | Stock Market Live Updates: Stock to buy today: CAMS');
    expect(unwire('BSE-SME: listing day')).toBe('BSE-SME: listing day');
  });
});

describe('a symbol with many stories opens on the few that matter', () => {
  const many = Array.from({length: 87}, (_, i) => story(`n${i}`, `Nifty story ${i}`, {}, new Date(NOW - (i + 1) * 60_000).toISOString()));
  const official = story('off', 'NSE circular on NIFTY', {marks: {official: true, classified: 'CLASSIFIED'}}, '2026-11-16T10:00:00Z');
  it('official, high impact or widely carried first, then the newest; the rest folded, nothing dropped', () => {
    const {lead, rest} = leadStories([...many, official]);
    expect(lead).toHaveLength(6);
    expect(lead.map((s) => s.key)).toContain(official.key);
    expect(lead.length + rest.length).toBe(88);
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><DrawerProvider><SymbolDetail row={{symbol: 'NIFTY', tie: 'position', ties: ['position'], why: 'You have an open position in NIFTY',
      india: false, move: {pct: null, text: ''}, stories: [...many, official], newestAt: many[0].publishedAt} as any} /></DrawerProvider></QueryClientProvider>);
    expect(html).toContain('82 more stories on NIFTY, newest first');
  });
});
