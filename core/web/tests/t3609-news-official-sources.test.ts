import {describe, it, expect} from 'vitest';
import {mapFeed, officialSourceHealth} from '../components/ai/news/model';

// T-3609: the official feeds (NSE filings, RBI, SEBI) each show their own health on the News feed card; a failing or
// unread source is named as such, never folded into "no news"; publisher feeds stay in the counts.
const sources = [
  {sourceId: 'nse-announcements', name: 'NSE corporate announcements', tier: 'OFFICIAL', health: 'OK', lastItemAt: '2026-11-14T16:12:43+00:00', lastOkAt: '2026-11-14T16:15:00+00:00'},
  {sourceId: 'sebi-updates', name: 'SEBI updates', tier: 'OFFICIAL', health: 'FAILING', lastError: 'HTTP Error 503'},
  {sourceId: 'rbi-notifications', name: 'RBI notifications', tier: 'OFFICIAL', health: 'NEVER_READ'},
  {sourceId: 'et-markets', name: 'Economic Times Markets', tier: 'PUBLISHER', health: 'OK'},
];

describe('official news source health', () => {
  it('lists each official source with its own state and its failure named', () => {
    const rows = officialSourceHealth({sources});
    expect(rows.map((r) => [r.id, r.state, r.line])).toEqual([
      ['nse-announcements', 'OK', 'answering'], ['sebi-updates', 'FAILING', 'failing: HTTP Error 503'],
      ['rbi-notifications', 'NEVER_READ', 'not read yet']]);
    expect(rows[0].lastItemAt).toBe('2026-11-14T16:12:43+00:00');
  });

  it('reaches the feed view, and an older page without sources shows none', () => {
    expect(mapFeed([{items: [], ingestion: {sources}} as never]).officialSources).toHaveLength(3);
    expect(mapFeed([{items: []} as never]).officialSources).toEqual([]);
    expect(officialSourceHealth({sources: [null, 'x', {tier: 'OFFICIAL'}] as unknown[]})).toEqual([
      {id: '', name: 'Official source', state: 'NEVER_READ', line: 'not read yet', lastItemAt: null, lastOkAt: null}]);
  });
});
