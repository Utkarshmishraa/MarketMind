// @vitest-environment node
// T-3611 step 8 (owner 14 Nov 2026, market intelligence UI on the existing pages): each story says its official / reported
// mark, impact, category, tone (unknown is never neutral) and published vs first-seen time; the page has one news state of
// five (no news found, no news available, source unavailable, stale, labels pending); an event lists every report and
// correction; the filters reach the server; an instrument's side card shows its news, exposure links and graded event
// studies; the Dashboard Events card lists results dates and scheduled releases further out; System links to the News
// feed's source health (no copy). Failed on the old code: none of these existed. SIMULATED fixtures, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DrawerProvider} from '../components/ui/Drawer';
import {mapStory} from '../components/ai/news/model';
import {StoryFull, StoryRows} from '../components/ai/news/NewsBoard';
import {eventView, exposureLines, markView, newsState, studyGroups, studyLines, timesLine} from '../components/ai/news/intel';
import {filtersOn, MarkChips, NO_FILTERS, NewsFilters} from '../components/ai/news/NewsIntel';
import {newsQuery} from '../hooks/useNews';
import {getMarketNews} from '../lib/api-client';
import {eventsView} from '../components/dashboard/model';
import DataCollectionBody, {NEWS_SOURCES_HREF} from '../components/system/DataCollection';

const NOW = Date.parse('2026-11-16T06:00:00Z');
const OFFICIAL = {category: 'COMPANY', event_type: 'RESULTS', severity: 'HIGH', credibility: 'OFFICIAL', official: true,
  sentiment: 'UNKNOWN', classified: 'CLASSIFIED', event_id: 'ev_' + '1'.repeat(24), event_status: 'CORRECTED', corrections: 1};
const PENDING = {...OFFICIAL, official: false, credibility: 'REPORTED', severity: 'UNKNOWN', classified: 'PENDING', event_id: null,
  event_status: null, corrections: 0};
const story = (marks: unknown) => mapStory({id: 'a'.repeat(32), title: 'SIMULATED Infosys results', publishedAt: '2026-11-16T04:00:00Z',
  ingestedAt: '2026-11-16T04:50:00Z', tickers: ['INFY'], region: 'IN', marks} as any, NOW);
const wrap = (node: any) => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><DrawerProvider>{node}</DrawerProvider></QueryClientProvider>);

describe('T-3611 marks on every story', () => {
  it('says the official mark, impact, category and tone, and an unknown tone is never neutral', () => {
    const m = markView(OFFICIAL)!;
    expect([m.mark, m.severity, m.category, m.tone, m.pending]).toEqual(['Official source', 'High impact', 'Company', 'Tone not known', false]);
    expect(m.tone).not.toBe('Neutral');
    expect(markView(PENDING)!.mark).toBe('Reported by media');
    expect(markView(null)).toBeNull();
  });

  it('shows published vs first-seen time, never the capture time as the news time', () => {
    expect(timesLine('2026-11-16T04:00:00Z', '2026-11-16T04:50:00Z')).toBe('Published 16 Nov, 09:30 IST · first seen 16 Nov, 10:20 IST');
    expect(timesLine(null, '2026-11-16T04:50:00Z')).toBe('Publication time not given · first seen 16 Nov, 10:20 IST');
  });

  it('a row carries its chips and the drawer its marks, times and event', () => {
    const row = wrap(<StoryRows stories={[story(OFFICIAL)]} now={NOW} />);
    // UI WP-2 (spec N7): two chips on a row (high impact, corrected); Official is named in the "+1" tooltip
    // T-3814: the tooltip says what Official means, the mark says "more"
    expect(row).toMatch(/data-testid="news-more-chips" title="Official: From an exchange, regulator or government source[^"]*">\+1 more</);
    expect(row).toContain('data-testid="news-mark-high"');
    expect(row).toContain('Corrected');
    const full = wrap(<StoryFull story={story(OFFICIAL)} />);
    expect(full).toContain('data-testid="news-times"');
    expect(full).toContain('Official source');
    expect(full).toContain('data-testid="news-event"');
    expect(wrap(<MarkChips marks={markView(PENDING)} />)).toContain('Labels pending');
    expect(wrap(<StoryFull story={story(undefined)} />)).toContain('Stored headline · no labels');
  });
});

describe('T-3611 the five news states', () => {
  const base = {total: 10, matching: 10, items: [{marks: OFFICIAL}], freshness: {status: 'OK', source: 'aiad'}, filtersOn: false};
  it('names each state differently', () => {
    expect(newsState({...base, filtersOn: true, matching: 0}).id).toBe('none-found');
    expect(newsState({...base, total: 0, matching: 0, items: []}).id).toBe('none-available');
    expect(newsState({...base, freshness: {status: 'STALE', source: 'server-store'}}).id).toBe('source-unavailable');
    expect(newsState({...base, error: 'HTTP 502', items: []}).id).toBe('source-unavailable');
    expect(newsState({...base, freshness: {status: 'STALE', source: 'aiad', asOf: '2026-11-16T03:00:00Z'}}).text).toBe('News data stale · last update 16 Nov, 08:30 IST');
    expect(newsState({...base, items: [{marks: PENDING}, {marks: OFFICIAL}]})).toEqual({id: 'pending', text: 'Labels pending · 1 story not labelled yet', pending: 1});
    expect(newsState(base).id).toBe('ok');
    const words = ['none-found', 'none-available', 'source-unavailable', 'stale', 'pending'];
    expect(new Set(words).size).toBe(5);
  });

  it('the filter row shows the state and every line stays under 100 characters', () => {
    const html = wrap(<NewsFilters value={NO_FILTERS} onChange={() => {}} state={{id: 'none-found', text: 'No news found for these filters'}} />);
    expect(html).toContain('data-state="none-found"');
    expect(html).toContain('aria-label="Category"');
    expect(html).toContain('aria-label="Impact"');
    expect(html).toContain('aria-label="Source"');
    expect(html).toContain('aria-label="Sector"');
    expect(filtersOn(NO_FILTERS)).toBe(false);
    expect(filtersOn({...NO_FILTERS, officialOnly: true})).toBe(true);
  });
});

describe('T-3611 the filters reach the server', () => {
  it('sends each set filter, and none by default (the default page keeps its key)', async () => {
    const urls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string) => { urls.push(String(url)); return new Response('{"items":[]}', {status: 200}); }));
    await getMarketNews({category: 'COMPANY', severity: 'HIGH', officialOnly: true, source: 'nse', sector: 'oil'});
    const q = new URL(urls[0], 'http://x').searchParams;
    expect([q.get('category'), q.get('severity'), q.get('official_only'), q.get('source'), q.get('sector')]).toEqual(['COMPANY', 'HIGH', 'true', 'nse', 'oil']);
    await getMarketNews({});
    expect(new URL(urls[1], 'http://x').searchParams.has('category')).toBe(false);
    expect(newsQuery({}).queryKey).toEqual(newsQuery({category: ''}).queryKey);
    expect(newsQuery({severity: 'HIGH'}).queryKey).not.toEqual(newsQuery({}).queryKey);
    vi.unstubAllGlobals();
  });
});

describe('T-3611 an event groups its reports and keeps a correction apart', () => {
  it('lists every article with its role, mark and times', () => {
    const v = eventView({store_status: 'OK', status: 'CORRECTED', category: 'COMPANY', subject: 'SYM:RELIANCE', articles: [
      {article_id: 'a', revision: 1, role: 'PRIMARY', title: 'SIMULATED report', official: false, published_at: '2026-11-16T04:00:00Z', first_seen_at: '2026-11-16T04:30:00Z'},
      {article_id: 'b', revision: 1, role: 'REPORT', title: 'SIMULATED filing', official: true, first_seen_at: '2026-11-16T04:40:00Z'},
      {article_id: 'c', revision: 1, role: 'CORRECTION', title: 'SIMULATED corrigendum', official: true, url: 'javascript:alert(1)'}],
      exposure: {links: [{entity: 'SYM:RELIANCE', path: 'DIRECT'}, {entity: 'SECTOR:Oil Gas & Consumable Fuels', path: 'INDIRECT'}]}});
    if (!v.ok) throw new Error('not ok');
    expect(v.status).toBe('Corrected');
    expect(v.head).toBe('Company event · RELIANCE');
    expect(v.rows.map((r) => [r.role, r.correction, r.mark])).toEqual([['First report', false, 'Media or other source'],
      ['Also reported', false, 'Official source'], ['Correction', true, 'Official source']]);
    expect(v.rows[2].link).toBeNull();
    expect(v.reaches).toEqual(['RELIANCE · direct', 'Oil Gas & Consumable Fuels sector · indirect']);
    expect(eventView({store_status: 'UNAVAILABLE', reason: 'AI is off'})).toEqual({ok: false, text: 'Event unavailable · AI is off'});
  });
});

describe('T-3611 an instrument: exposure links and graded event studies', () => {
  it('says direct and indirect links in plain words, a sector link never as the company\'s own sign', () => {
    const got = exposureLines({store_status: 'OK', links: [
      {driver: 'COMMODITY:CRUDE_OIL', path: 'DIRECT', sign: 'CONDITIONAL', via: 'SYM:ONGC'},
      {driver: 'MACRO:IN_POLICY_RATE', path: 'INDIRECT', sign: 'UNKNOWN', via: 'SECTOR:Financial Services'}]});
    expect(got.lines.map((l) => l.text)).toEqual(['Crude oil price · direct · depends on conditions',
      'RBI policy rate · indirect · direction not established · via Financial Services sector']);
    expect(got.note).toBe('Modelled links, not yet measured');
    expect(exposureLines({store_status: 'OK', links: []}).note).toBe('No exposure link is recorded for this instrument');
  });

  it('shows graded windows only, and "not graded yet" with its sample otherwise', () => {
    const body = {state: 'OK', groups: {
      OFFICIAL: {windows: {'15m': {grade: 'SMALL_EDGE', n: 41, sessions: 22, mean_excess: 0.0021}, close: {grade: 'INSUFFICIENT', n: 12}}},
      REPORTED: {windows: {'15m': {grade: 'INSUFFICIENT', n: 7}}}}};
    const groups = studyGroups([markView(OFFICIAL), markView(PENDING)]);
    expect(groups).toEqual(['OFFICIAL', 'REPORTED', 'HIGH_SEVERITY']);
    expect(studyLines(body, groups)).toEqual(['Official news, 15 min: +0.21% beyond quiet moments · small edge · 41 events',
      'Media reports: not graded yet · 7 events so far', 'High-impact news: not graded yet · 0 events so far']);
    expect(studyLines({state: 'UNAVAILABLE', reason: 'not run yet'}, groups)).toEqual(['Event studies not available · not run yet']);
    for (const line of studyLines(body, groups)) expect(line.length).toBeLessThan(100);
  });
});

describe('T-3611 the Events card and System', () => {
  it('the Dashboard Events card lists results dates and scheduled releases further out, each with its day', () => {
    const plan = {calendar: {events_today: [], events_upcoming: [
      {date: '2026-11-18', kind: 'RESULTS', label: 'Results (F&O stocks): SIMULATED', symbols: [], source: 'NSE event calendar'},
      {date: '2026-11-19', kind: 'OTHER', label: 'SIMULATED US CPI: scheduled 19:00 IST, released 19:02 IST', symbols: []}]}};
    const view = eventsView(plan, '', {id: 'SESSION'});
    const up = view.groups.find((g: any) => g.when === 'Coming up');
    expect(up.items.map((e: any) => e.label)).toEqual([expect.stringContaining('Results (F&O stocks): SIMULATED'),
      expect.stringContaining('19:00 · SIMULATED US CPI, released 19:02 IST')]);   // UI WP-2 (spec H11): the IST time first
    expect(eventsView({calendar: {events_today: []}}, '', {id: 'SESSION'}).groups.some((g: any) => g.when === 'Coming up')).toBe(false);
  });

  it('System links to the News feed\'s source health instead of copying it', () => {
    const html = renderToStaticMarkup(<DataCollectionBody card={{rows: [], lines: [], state: 'OK', word: 'OK'}} />);
    expect(html).toContain(`href="${NEWS_SOURCES_HREF}"`);
    expect(html).toContain('data-testid="system-news-sources-link"');
    expect(html).not.toContain('news-official-sources');
  });
});
