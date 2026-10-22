import {describe, expect, it, vi} from 'vitest';
import {MONITOR_PATH, readAlertsView} from '../components/alerts-global/model.js';
import {monitorFeedSnapshot, publishMonitor, publishMonitorAcks, publishMonitorUnchanged, resetMonitorFeed} from '../components/alerts-global/monitor-feed.js';

describe('T-1269 compact monitor read', () => {
  it('uses the alerts view and sends the last ETag on revalidation', async () => {
    expect(MONITOR_PATH).toBe('/api/orchestrator/monitor?mode=live&view=alerts');
    const fetcher = vi.fn().mockResolvedValue({status: 200, ok: true, headers: new Headers({ETag: 'alerts-abc'}), json: async () => ({view: 'alerts', alerts: []})});
    const first = await readAlertsView(fetcher, 'https://local.test' + MONITOR_PATH, null);
    expect(first).toMatchObject({unchanged: false, etag: 'alerts-abc', data: {view: 'alerts'}});
    const secondResponse = {status: 304, ok: false, headers: new Headers({ETag: 'alerts-abc'})};
    fetcher.mockResolvedValue(secondResponse);
    const second = await readAlertsView(fetcher, 'https://local.test' + MONITOR_PATH, first.etag);
    expect(second).toMatchObject({unchanged: true, etag: 'alerts-abc', data: null});
    expect(fetcher.mock.calls[0][1].headers).toEqual({Accept: 'application/json'});
    expect(fetcher.mock.calls[1][1].headers).toEqual({'Accept': 'application/json', 'If-None-Match': 'alerts-abc'});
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
    await expect(readAlertsView(async () => ({status: 200, ok: true, headers: new Headers(), json: async () => ({alerts: []})}),
      'https://local.test' + MONITOR_PATH, null)).rejects.toThrow('unknown alerts view');
  });
});
