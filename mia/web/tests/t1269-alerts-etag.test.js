import {afterEach, describe, expect, it, vi} from 'vitest';
import {MONITOR_PATH} from '../components/alerts-global/monitor-paths.js';
import {readAlerts} from '../components/alerts-global/useGlobalAlerts.js';
import {DATASETS} from '../hooks/query-core';
import {monitorFeedSnapshot, publishMonitor, publishMonitorAcks, publishMonitorUnchanged, resetMonitorFeed} from '../components/alerts-global/monitor-feed.js';

const response = (status, body, etag) => new Response(status === 304 ? null : JSON.stringify(body),
  {status, headers: {'content-type': 'application/json', ...(etag ? {ETag: etag} : {})}});
afterEach(() => vi.unstubAllGlobals());

describe('T-1269 compact monitor read', () => {
  it('uses the alerts view (the monitorAlerts dataset) and sends the last ETag on revalidation', async () => {
    expect(MONITOR_PATH).toBe('/api/orchestrator/monitor?mode=live&view=alerts');
    expect(DATASETS.monitorAlerts.path).toBe(MONITOR_PATH);
    const fetch = vi.fn().mockResolvedValueOnce(response(200, {view: 'alerts', alerts: []}, '"alerts-abc"'))
      .mockResolvedValueOnce(response(304, null, '"alerts-abc"'));
    vi.stubGlobal('fetch', fetch);
    const first = await readAlerts(null);
    expect(first).toMatchObject({unchanged: false, data: {view: 'alerts'}});
    const second = await readAlerts(first.data);
    expect(second.unchanged).toBe(true);                       // a 304 is the kept body itself
    expect(fetch.mock.calls[1][1].headers).toEqual({Accept: 'application/json', 'If-None-Match': '"alerts-abc"'});
  });

  it('keeps the last payload and fetched time on a 304 while acknowledgements can refresh', () => {
    resetMonitorFeed();
    publishMonitor({data: {view: 'alerts', alerts: [{event_id: 'newest'}]}, at: 1000});
    publishMonitorUnchanged();
    publishMonitorAcks({acks: {acks: [{key: 'newest', acked: true}]}});
    expect(monitorFeedSnapshot()).toMatchObject({data: {view: 'alerts', alerts: [{event_id: 'newest'}]}, at: 1000,
      acks: {acks: [{key: 'newest', acked: true}]}, error: ''});
    resetMonitorFeed();
  });

  it('rejects an unexpected response shape instead of treating it as an alerts view', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, {alerts: []}, '"other"')));
    await expect(readAlerts(null)).rejects.toThrow('unknown alerts view');
  });
});
