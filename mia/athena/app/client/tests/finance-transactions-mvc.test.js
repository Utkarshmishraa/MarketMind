import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createFinanceTransactionsController } from '../lib/server/finance/transactions-controller.js';
import { createFinanceTransactionsService } from '../lib/server/finance/transactions-service.server.js';
import {
  financeTransactionCreateRequestDto,
  financeTransactionDto,
  financeTransactionsErrorDto,
  financeTransactionsResponseDto,
} from '../lib/server/finance/transactions-dto.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'finance', 'transactions', 'route.js'), 'utf8');

describe('finance transactions MVC boundary', () => {
  it('keeps the route as a thin GET and POST adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(6);
    expect(routeSource).toContain('financeTransactionsController.get(request)');
    expect(routeSource).toContain('financeTransactionsController.post(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackend\(|FALLBACK/);
  });

  it('preserves GET/POST response bodies and upstream status codes', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 206, body: { items: [], total: 0 } }),
      post: vi.fn().mockResolvedValue({ status: 201, body: { id: 't1', amount: 200 } }) };
    const controller = createFinanceTransactionsController(service, (body, options) => ({ body, status: options.status }));
    const request = { url: 'http://localhost/api/finance/transactions?account_id=acct-1' };
    expect(await controller.get(request)).toEqual({ body: { items: [], total: 0 }, status: 206 });
    expect(service.get).toHaveBeenCalledWith('acct-1');
    expect(await controller.post({ json: async () => ({ accountId: 'acct-1' }) })).toEqual({
      body: { id: 't1', amount: 200 }, status: 201,
    });
  });

  it('keeps malformed POST JSON on the existing offline response contract', async () => {
    const controller = createFinanceTransactionsController({ get: vi.fn(), post: vi.fn() },
      (body, options) => ({ body, status: options.status }));
    expect(await controller.post({ json: async () => { throw new Error('bad JSON'); } })).toEqual({
      body: { message: 'AI service offline' }, status: 503,
    });
  });

  it('encodes the account filter and keeps no-store/timeout behavior', async () => {
    const request = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ items: [], total: 0 }) });
    const service = createFinanceTransactionsService({ backendUrl: () => 'http://athena:8000', request });
    await service.get('acct/one & two');
    expect(request).toHaveBeenCalledOnce();
    const [url, options] = request.mock.calls[0];
    expect(url).toBe('http://athena:8000/finance/transactions?account_id=acct%2Fone%20%26%20two');
    expect(options.cache).toBe('no-store');
    expect(options.signal).toBeInstanceOf(AbortSignal);
  });

  it('allowlists transaction request, response, and collection fields', () => {
    expect(financeTransactionCreateRequestDto({ accountId: 'a1', type: 'expense', category: 'rent', amount: 10,
      note: 'rent', postedAt: '2026-10-12T09:00:00Z', hidden: 'secret' })).toEqual({
      accountId: 'a1', type: 'expense', category: 'rent', amount: 10, note: 'rent', postedAt: '2026-10-12T09:00:00Z',
    });
    expect(financeTransactionDto({ id: 't1', accountId: 'a1', type: 'expense', category: 'rent', amount: 10,
      note: 'rent', postedAt: '2026-10-12T09:00:00Z', internalPath: '/hidden' })).toEqual({
      id: 't1', accountId: 'a1', type: 'expense', category: 'rent', amount: 10,
      note: 'rent', postedAt: '2026-10-12T09:00:00Z',
    });
    expect(financeTransactionsResponseDto({ items: [{ id: 't1', unknown: true }], total: 1, raw: 'secret' }))
      .toEqual({ items: [{ id: 't1' }], total: 1 });
    expect(financeTransactionsErrorDto({ detail: 'Account not found', traceback: 'hidden' }))
      .toEqual({ detail: 'Account not found' });
  });

  it('keeps POST request allowlisted and preserves upstream errors and offline fallbacks', async () => {
    const request = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ id: 't1', accountId: 'a1',
      type: 'income', category: 'salary', amount: 5000, note: '', postedAt: '2026-10-12T09:00:00Z', internalId: 8 }) });
    const service = createFinanceTransactionsService({ backendUrl: () => 'http://athena:8000', request });
    const created = await service.post({ accountId: 'a1', type: 'income', category: 'salary', amount: 5000,
      note: '', postedAt: '2026-10-12T09:00:00Z', hidden: 'secret' });
    expect(created.body).not.toHaveProperty('internalId');
    expect(JSON.parse(request.mock.calls[0][1].body)).not.toHaveProperty('hidden');

    const error = createFinanceTransactionsService({ request: vi.fn().mockResolvedValue({ ok: false, status: 404,
      json: async () => ({ detail: 'Account not found', internalPath: '/hidden' }) }) });
    expect(await error.post({ accountId: 'missing' })).toEqual({ status: 404, body: { detail: 'Account not found' } });

    const offline = createFinanceTransactionsService({ request: vi.fn().mockRejectedValue(new Error('timeout')) });
    expect(await offline.get()).toEqual({ status: 200, body: { transactions: [], offline: true } });
    expect(await offline.post({})).toEqual({ status: 503, body: { message: 'AI service offline' } });

    const malformed = createFinanceTransactionsService({ request: vi.fn().mockResolvedValue({ ok: true, status: 200,
      json: async () => { throw new Error('invalid JSON'); } }) });
    expect(await malformed.get()).toEqual({ status: 200, body: { transactions: [], offline: true } });
  });
});
