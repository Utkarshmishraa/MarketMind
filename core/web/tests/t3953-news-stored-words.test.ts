// @vitest-environment node
// T-3953 (reopened, live 19 Nov 2026: with '30 days', and once '7 days', News printed "AI news service unavailable ·
// showing stored headlines only" with 0 stories while the AI page said the model was loaded, and the Feed tile said
// "OK all read"). The page now says what happened to THIS read from the read's own reason (the news store gave no
// answer / the read took too long / AI is off), says when there is no stored headline to show, and the Feed tile says
// "Stored" with the same reason. Fails on the old code: one fixed sentence for every reason, "OK all read" on the tile.
// The answers are SIMULATED in the server's shape (the reasons are the live 19 Nov ones).
import {describe, expect, it} from 'vitest';
import {newsState, storedReadWhy} from '../components/ai/news/intel';
import {newsKpis} from '../components/ai/news/news-screens';

const STORE = 'the AI news store could not be read (OperationalError); showing the last stored headlines (read-only)';
const SLOW = 'AI service did not answer (ReadTimeout); showing the last stored headlines (read-only)';
const OFF = 'AI is off: start it on System; showing the last stored headlines (read-only)';
const stored = (reason: string) => ({status: 'STALE', source: 'server-store', reason, asOf: '2026-10-22T00:25:58Z'});
const facts = (reason: string, items: Array<{marks?: unknown}> = []) =>
  ({total: items.length, matching: items.length, items, filtersOn: false, freshness: stored(reason)});

describe('a read answered from the older stored headlines says why', () => {
  it('names the reason of this read, never one sentence for all and never an error class', () => {
    expect(newsState(facts(STORE)).text).toBe('The news store could not answer this read · no stored headlines for this choice');
    expect(newsState(facts(SLOW, [{}])).text).toBe('This news read took too long · showing older stored headlines only');
    expect(newsState(facts(OFF, [{}])).text).toBe('AI is off, so the news store was not read · showing older stored headlines only');
    for (const reason of [STORE, SLOW, OFF, 'AI service refused the news read (HTTP 503)']) {
      const said = newsState(facts(reason)).text;
      expect(said).not.toMatch(/OperationalError|ReadTimeout|HTTP|AI news service unavailable/);
      expect(newsState(facts(reason)).id).toBe('source-unavailable');
    }
  });
  it('says AI is off only when the reason is that', () => {
    expect(storedReadWhy(STORE).short).toBe('store gave no answer');
    expect(storedReadWhy(SLOW).short).toBe('read took too long');
    expect(storedReadWhy(OFF).short).toBe('AI is off');
    expect(storedReadWhy('Stored news, not refreshed on the local copy (read-only)').short).toBe('local copy, not refreshed');
    expect(storedReadWhy('').short).toBe('no usable answer');
  });
  it('the Feed tile is not "OK all read" for such a read', () => {
    const tile = (freshness: unknown) => newsKpis([{fetchedAt: '2026-11-19T03:33:24Z', items: [], freshness,
      ingestion: {sourceCount: 0, errors: [], sources: []}} as any],
      {stories: [], view: {mine: [], watch: [], other: [], market: []}, now: Date.parse('2026-11-19T03:35:00Z')}).find((k) => k.id === 'feed');
    expect(tile(stored(STORE))).toMatchObject({value: 'Stored', change: 'store gave no answer', state: 'act'});
    expect(tile(stored(SLOW))).toMatchObject({value: 'Stored', change: 'read took too long', state: 'act'});
    expect(tile({status: 'OK', source: 'aiad', reason: null})).toMatchObject({value: 'OK', change: 'all read'});
  });
});
