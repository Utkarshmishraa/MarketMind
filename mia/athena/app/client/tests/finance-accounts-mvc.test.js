import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createFinanceAccountsController } from '../lib/server/finance/accounts-controller.js';
import { createFinanceAccountsService } from '../lib/server/finance/accounts-service.server.js';
import {
  financeAccountCreateRequestDto,
  financeAccountDto,
  financeAccountsErrorDto,
  financeAccountsResponseDto,
} from '../lib/server/finance/accounts-dto.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'finance', 'accounts', 'route.js'), 'utf8');

describe('finance accounts MVC boundary', () => {
  it('keeps the route as a thin GET and POST adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(6);
    expect(routeSource).toContain('financeAccountsController.get()');
    expect(routeSource).toContain('financeAccountsController.post(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackend\(|FALLBACK/);
  });

  it('maps GET and POST results to their exact HTTP statuses and bodies', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 206, body: { items: [], total: 0 } }),
      post: vi.fn().mockResolvedValue({ status: 201, body: { id: 'a1', name: 'Salary' } }) };
    const controller = createFinanceAccountsController(service, (body, options) => ({ body, status: options.status }));
    expect(await controller.get()).toEqual({ body: { items: [], total: 0 }, status: 206 });
    expect(await controller.post({ json: async () => ({ name: 'Salary' }) })).toEqual({
      body: { id: 'a1', name: 'Salary' }, status: 201,
    });
    expect(service.post).toHaveBeenCalledWith({ name: 'Salary' });
  });

  it('keeps malformed POST JSON on the established offline response contract', async () => {
    const controller = createFinanceAccountsController({ get: vi.fn(), post: vi.fn() },
      (body, options) => ({ body, status: options.status }));
    expect(await controller.post({ json: async () => { throw new Error('bad JSON'); } })).toEqual({
      body: { message: 'AI service offline' }, status: 503,
    });
  });

  it('uses Athena with no-store and a ten-second timeout for GET and POST', async () => {
    const request = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ items: [], total: 0 }) });
    const service = createFinanceAccountsService({ backendUrl: () => 'http://athena:8000', request });
    await service.get();
    await service.post({ name: 'Salary', bankName: 'SBI', currency: 'INR', openingBalance: 1500, internalPath: '/hidden' });
    expect(request).toHaveBeenCalledTimes(2);
    const [getUrl, getOptions] = request.mock.calls[0];
    expect(getUrl).toBe('http://athena:8000/finance/accounts');
    expect(getOptions.cache).toBe('no-store');
    expect(getOptions.signal).toBeInstanceOf(AbortSignal);
    const [postUrl, postOptions] = request.mock.calls[1];
    expect(postUrl).toBe(getUrl);
    expect(postOptions).toMatchObject({ method: 'POST', cache: 'no-store', headers: { 'content-type': 'application/json' } });
    expect(JSON.parse(postOptions.body)).toEqual({ name: 'Salary', bankName: 'SBI', currency: 'INR', openingBalance: 1500 });
  });

  it('allowlists account request, response, and collection fields', () => {
    expect(financeAccountCreateRequestDto({ name: 'Salary', bankName: 'SBI', currency: 'INR', openingBalance: 1500, secret: 'x' }))
      .toEqual({ name: 'Salary', bankName: 'SBI', currency: 'INR', openingBalance: 1500 });
    expect(financeAccountDto({ id: 'a1', name: 'Salary', bankName: 'SBI', currency: 'INR', currentBalance: 1500,
      createdAt: '2026-10-12T09:00:00Z', internalPath: '/hidden' })).toEqual({
      id: 'a1', name: 'Salary', bankName: 'SBI', currency: 'INR', currentBalance: 1500, createdAt: '2026-10-12T09:00:00Z',
    });
    expect(financeAccountsResponseDto({ items: [{ id: 'a1', name: 'Salary', hidden: true }], total: 1, raw: 'hidden' }))
      .toEqual({ items: [{ id: 'a1', name: 'Salary' }], total: 1 });
    expect(financeAccountsErrorDto({ detail: 'bad request', message: 'bad request', traceback: 'hidden' }))
      .toEqual({ detail: 'bad request', message: 'bad request' });
  });

  it('preserves upstream status and safe errors, with the established GET and POST fallbacks', async () => {
    const error = createFinanceAccountsService({ request: vi.fn().mockResolvedValue({ ok: false, status: 422,
      json: async () => ({ detail: 'Invalid account', internalPath: '/hidden' }) }) });
    expect(await error.get()).toEqual({ status: 422, body: { detail: 'Invalid account' } });
    expect(await error.post({ name: 'Salary' })).toEqual({ status: 422, body: { detail: 'Invalid account' } });

    const timeout = createFinanceAccountsService({ request: vi.fn().mockRejectedValue(new Error('timeout')) });
    expect(await timeout.get()).toEqual({ status: 200, body: { accounts: [], offline: true } });
    expect(await timeout.post({ name: 'Salary' })).toEqual({ status: 503, body: { message: 'AI service offline' } });

    const malformed = createFinanceAccountsService({ request: vi.fn().mockResolvedValue({ ok: true, status: 200,
      json: async () => { throw new Error('invalid JSON'); } }) });
    expect(await malformed.get()).toEqual({ status: 200, body: { accounts: [], offline: true } });
  });
});
