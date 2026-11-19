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
      {id: '', name: 'Official source', state: 'NEVER_READ', line: 'not read yet', lastItemAt: null, lastOkAt: null, lastItemsAt: null, noGoodRead: false, about: '', errors: []}]);
  });

  // T-4084 (2): each source's last good read (the last one that listed anything) is served apart from its last answer;
  // SEBI's feed answered all day on 17-19 Nov and listed nothing, and the row could not say since when
  it('carries the last good read, and says when none is on record', () => {
    const rows = officialSourceHealth({sources: [
      {sourceId: 'nse-board-meetings', name: 'NSE board meetings', tier: 'OFFICIAL', health: 'EMPTY',
        lastOkAt: '2026-11-19T01:59:40+00:00', lastItemsAt: '2026-11-18T15:46:41+00:00'},
      {sourceId: 'sebi-updates', name: 'SEBI updates', tier: 'OFFICIAL', health: 'EMPTY', lastOkAt: '2026-11-19T01:59:40+00:00', lastItemsAt: null},
      {sourceId: 'google-news', name: 'Google News searches', tier: 'AGGREGATOR', health: 'OK', lastOkAt: '2026-11-19T02:15:32+00:00', lastItemsAt: null}]});
    expect(rows.map((r) => [r.id, r.lastItemsAt, r.noGoodRead])).toEqual([   // old: neither field
      ['nse-board-meetings', '2026-11-18T15:46:41+00:00', false], ['sebi-updates', null, true], ['google-news', null, false]]);
  });

  // T-3611: the registry fields (kind of source, polling, retention, reuse, credit) and the error history are shown;
  // an aggregator is listed beside the official sources; a publisher feed still is not.
  it('shows each registry source with its facts and recent failures', () => {
    const rows = officialSourceHealth({sources: [
      {sourceId: 'fed-press-all', name: 'Federal Reserve press releases', tier: 'OFFICIAL', health: 'FAILING', lastError: 'timed out',
        classification: 'OFFICIAL', pollingSeconds: 1800, retentionDays: 90, redistribution: 'NONE: owner-only display',
        attribution: 'Source: Federal Reserve', errorHistory: [{at: '2026-11-14T18:00:00+00:00', error: 'timed out'}, {at: 'x', error: 'HTTP 503'}]},
      {sourceId: 'gdelt-doc', name: 'GDELT', tier: 'AGGREGATOR', health: 'DISCOVERED', classification: 'AGGREGATOR'},
      {sourceId: 'et-markets', tier: 'PUBLISHER', health: 'OK'}]});
    expect(rows.map((r) => r.id)).toEqual(['fed-press-all', 'gdelt-doc']);
    expect(rows[0].about).toBe('official issuer · read at most every 30 min · kept 90 days · shown to you only, never republished · Source: Federal Reserve');
    expect(rows[0].errors).toEqual(['timed out', 'HTTP 503']);
    expect([rows[1].line, rows[1].about]).toEqual(['not checked yet', 'aggregator']);
  });

  // T-4051: a feed that answered with an empty list (SEBI, 17 Nov 2026) is not failing; the Google News searches are
  // one aggregator row with their last good answer
  it('says an empty feed answered and lists the Google searches row', () => {
    const rows = officialSourceHealth({sources: [
      {sourceId: 'sebi-updates', name: 'SEBI updates', tier: 'OFFICIAL', health: 'EMPTY', lastOkAt: '2026-11-17T14:32:53+00:00'},
      {sourceId: 'google-news', name: 'Google News searches (55 feeds read)', tier: 'AGGREGATOR', health: 'DEGRADED',
        lastOkAt: '2026-11-17T14:32:53+00:00', lastError: '2 of 55 searches failing; newest: no answer within 4 s'}]});
    expect(rows.map((r) => [r.id, r.line, r.lastOkAt])).toEqual([
      ['sebi-updates', 'answering, lists nothing now', '2026-11-17T14:32:53+00:00'],
      ['google-news', 'degraded: 2 of 55 searches failing; newest: no answer within 4 s', '2026-11-17T14:32:53+00:00']]);
  });
});
