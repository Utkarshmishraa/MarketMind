// @vitest-environment node
// T-4217 (live 19 Nov 2026, 16:05-16:22: the AI service answered HTTP 429 to the broker's reads and News printed "No
// configured news sources responded. Check the AI service logs"; an index with no story said "no usable answer").
// Simulated answers in the broker's shape. Fails on the old code: the same fixed sentences for every cause.
import {describe, expect, it} from 'vitest';
import {newsState, storedReadWhy} from '../components/ai/news/intel';
import {mapFeed} from '../components/ai/news/model';

const SLOW = 'the AI service asked us to slow down: showing stored headlines (read-only)';
const stored = (reason: string) => ({status: 'STALE', source: 'server-store', reason, asOf: null});

describe('a 429 from the AI service is said as it is', () => {
  it('names the cause on the page state and the Feed tile line', () => {
    expect(storedReadWhy(SLOW)).toEqual({text: 'The AI service asked us to slow down', short: 'AI asked us to slow down'});
    const facts = {total: 0, matching: 0, items: [], filtersOn: false, freshness: stored(SLOW)};
    expect(newsState(facts).text).toBe('The AI service asked us to slow down · no stored headlines for this choice');
  });
  it('an empty stored answer never says that no sources responded', () => {
    const feed = mapFeed([{items: [], total: 0, fetchedAt: '2026-11-19T10:40:00Z', ingestion: {sourceCount: 0, errors: []},
      freshness: stored(SLOW)} as any]);
    expect(feed.noSources).toBe('The AI service asked us to slow down · no stored headlines to show.');
    const plain = mapFeed([{items: [], total: 0, fetchedAt: '2026-11-19T10:40:00Z', ingestion: {sourceCount: 0, errors: []}} as any]);
    expect(plain.noSources).toMatch(/^No configured news sources responded/);   // a service that answered nothing keeps its words
  });
  it('an index the service answered for, with no story in the window, says so', () => {
    const facts = {total: 0, matching: 0, items: [], filtersOn: true, focus: 'NIFTY FPI 150',
      freshness: {status: 'OK', source: 'aiad', reason: null, asOf: '2026-11-19T10:40:00Z'}};
    expect(newsState(facts)).toMatchObject({id: 'none-found', text: 'No stories for NIFTY FPI 150 in this window'});
    expect(newsState({...facts, focus: undefined}).text).toBe('No news found for these filters');
  });
});
