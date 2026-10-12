import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createFinanceSalaryCreditController } from '../lib/server/finance/salary-credit-controller.js';
import { createFinanceSalaryCreditService } from '../lib/server/finance/salary-credit-service.server.js';
import { allocationRecommendationDto, salaryCreditRequestDto } from '../lib/server/finance/salary-credit-dto.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'finance', 'salary-credit', 'route.js'), 'utf8');
const successPayload = {
  accountId: 'acc-1', salaryAmount: 50000, currency: 'INR',
  buckets: [
    { bucket: 'essentials', amount: 25000, ratio: 0.5, internalId: 'hidden' },
    { bucket: 'emergency_fund', amount: 10000, ratio: 0.2 },
    { bucket: 'investment', amount: 10000, ratio: 0.2 },
    { bucket: 'buffer', amount: 5000, ratio: 0.1 },
    { bucket: 'unknown', amount: 1, ratio: 1 },
  ],
  explanationCard: {
    id: 'salary-1', moduleTag: 'finance', title: 'Salary allocation', summary: 'Suggested split',
    summaryParts: ['Monthly salary'], confidence: 0.8, sourceCount: 1, timestamp: '2026-10-12T09:00:00Z',
    detail: { accountId: 'acc-1', allocationSummary: 'Split', forecastWindowDays: 30, forecastDelta: 5000, internalPath: '/hidden' },
    apiKey: 'hidden',
  },
  internalPath: '/hidden',
};

describe('finance salary credit MVC boundary', () => {
  it('keeps the route as a thin POST adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('financeSalaryCreditController.post(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackendUrl\(/);
  });

  it('maps only the salary-credit request fields', () => {
    expect(salaryCreditRequestDto({ accountId: 'acc-1', amount: 50000, postedAt: '2026-10-01', note: 'Salary', token: 'secret' }))
      .toEqual({ accountId: 'acc-1', amount: 50000, postedAt: '2026-10-01', note: 'Salary' });
  });

  it('maps controller success and upstream status without changing the response body contract', async () => {
    const service = { post: vi.fn().mockResolvedValue({ status: 422, body: { detail: 'Unknown account' } }) };
    const controller = createFinanceSalaryCreditController(service);
    const response = await controller.post({ json: async () => ({ accountId: 'acc-1' }) });
    expect(service.post).toHaveBeenCalledWith({ accountId: 'acc-1' });
    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({ detail: 'Unknown account' });
  });

  it('posts an allowlisted body with no-store and a bounded timeout', async () => {
    const request = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => successPayload });
    const service = createFinanceSalaryCreditService({ backendUrl: () => 'http://athena:8000', request });
    expect(await service.post({ accountId: 'acc-1', amount: 50000, postedAt: '2026-10-01', ignored: 'secret' }))
      .toEqual({ status: 200, body: allocationRecommendationDto(successPayload) });
    const [url, options] = request.mock.calls[0];
    expect(url).toBe('http://athena:8000/finance/salary-credit');
    expect(options.method).toBe('POST');
    expect(options.cache).toBe('no-store');
    expect(options.signal).toBeInstanceOf(AbortSignal);
    expect(JSON.parse(options.body)).toEqual({ accountId: 'acc-1', amount: 50000, postedAt: '2026-10-01' });
  });

  it('allowlists recommendation buckets and explanation fields', () => {
    const result = allocationRecommendationDto(successPayload);
    expect(result.buckets).toHaveLength(4);
    expect(JSON.stringify(result)).not.toContain('hidden');
    expect(result.explanationCard.detail).not.toHaveProperty('internalPath');
    expect(result.explanationCard).not.toHaveProperty('apiKey');
  });

  it('preserves upstream error status while redacting unrecognized fields', async () => {
    const service = createFinanceSalaryCreditService({
      request: vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: 'AI service unavailable', traceback: 'secret', internalPath: '/secret' }) }),
    });
    expect(await service.post({})).toEqual({ status: 503, body: { detail: 'AI service unavailable' } });
  });

  it('uses the established 502 fallback for timeouts and malformed responses', async () => {
    const timeout = createFinanceSalaryCreditService({ request: vi.fn().mockRejectedValue(new Error('private upstream detail')) });
    expect(await timeout.post({})).toEqual({ status: 502, body: { message: 'AI service unavailable' } });
    const malformed = createFinanceSalaryCreditService({ request: vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => { throw new Error('invalid json'); } }) });
    expect(await malformed.post({})).toEqual({ status: 502, body: { message: 'AI service unavailable' } });
  });
});
