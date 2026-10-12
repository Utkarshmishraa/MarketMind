import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createTickerScanController } from '../lib/server/tickers/scan-controller.js';
import { createTickerScanService } from '../lib/server/tickers/scan-service.server.js';
import { tickerScanNonJsonDto } from '../lib/server/tickers/scan-dto.js';

const source = (path) => readFileSync(join(__dirname, '..', path), 'utf8');

describe('ticker scan MVC boundary', () => {
  it('keeps both route handlers as thin adapters', () => {
    const statusRoute = source('app/api/tickers/scan/status/route.js');
    const runRoute = source('app/api/tickers/scan/run/route.js');
    expect(statusRoute.split(/\r?\n/).length).toBeLessThanOrEqual(6);
    expect(runRoute.split(/\r?\n/).length).toBeLessThanOrEqual(6);
    expect(statusRoute).toContain('tickerScanController.getStatus(request)');
    expect(runRoute).toContain('tickerScanController.run(request)');
    expect(`${statusRoute}\n${runRoute}`).not.toMatch(/\bhttp\.request|NextResponse\.json|serverBackendRequestOptions/);
  });

  it('serves last-good status with age, then the offline DTO', async () => {
    const requestBackend = vi.fn()
      .mockResolvedValueOnce({ status: 200, data: { running: true, lastError: null } })
      .mockRejectedValueOnce(new Error('backend timeout'))
      .mockRejectedValueOnce(new Error('offline'));
    let clock = 1000;
    const service = createTickerScanService({ requestBackend, now: () => clock });
    const request = new Request('http://localhost/api/tickers/scan/status', { headers: { 'x-request-id': 'scan-1' } });

    expect(await service.getStatus(request)).toEqual({ status: 200, data: { running: true, lastError: null } });
    clock = 1250;
    expect(await service.getStatus(request)).toEqual({ status: 200, data: {
      running: true, lastError: 'backend timeout', stale: true, staleAgeMs: 250,
    } });
    expect(requestBackend).toHaveBeenNthCalledWith(1, 'GET', '/tickers/scan/status', 10000, expect.objectContaining({ 'x-request-id': 'scan-1' }));
    const offlineService = createTickerScanService({ requestBackend: vi.fn().mockRejectedValue(new Error('offline')) });
    expect(await offlineService.getStatus(new Request('http://localhost/api/tickers/scan/status'))).toEqual({ status: 200, data: {
      running: false, lastRunAt: null, lastDurationMs: 0, lastError: 'offline', activeTickers: 0,
      totalAlerts: 0, lastRun: null, intervalSeconds: 60, offline: true,
    } });
  });

  it('keeps scan query mapping, non-JSON fallback, and timeout acceptance contract', async () => {
    const requestBackend = vi.fn()
      .mockResolvedValueOnce({ status: 202, data: { message: 'accepted' } })
      .mockRejectedValueOnce(new Error('backend timeout'))
      .mockRejectedValueOnce(new Error('socket closed'));
    const controller = createTickerScanController(createTickerScanService({ requestBackend }));
    const request = () => new Request('http://localhost/api/tickers/scan/run', {
      method: 'POST', body: JSON.stringify({ forceUniverseRefresh: true, maxSymbols: '12' }),
      headers: { 'content-type': 'application/json' },
    });

    const accepted = await controller.run(request());
    expect(accepted.status).toBe(202);
    expect(requestBackend).toHaveBeenNthCalledWith(1, 'POST', '/tickers/scan/run?force_universe_refresh=true&max_symbols=12', 6000, {}, 'raw');
    const timedOut = await controller.run(request());
    expect(timedOut.status).toBe(202);
    expect(await timedOut.json()).toMatchObject({ accepted: false, running: true, source: 'manual_trigger_timeout' });
    const unavailable = await controller.run(request());
    expect(unavailable.status).toBe(503);
    expect(await unavailable.json()).toEqual({ message: 'Ticker scan proxy could not reach the AI service.', detail: 'socket closed' });
    expect(tickerScanNonJsonDto('<html>upstream error</html>')).toEqual({
      message: 'Ticker scan proxy received a non-JSON backend response.', raw: '<html>upstream error</html>',
    });
  });
});
