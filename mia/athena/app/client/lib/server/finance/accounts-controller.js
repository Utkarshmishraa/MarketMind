import { NextResponse } from 'next/server';
import { financeAccountsService } from './accounts-service.server.js';

export function createFinanceAccountsController(service = financeAccountsService, json = NextResponse.json) {
  return {
    async get() {
      const result = await service.get();
      return json(result.body, { status: result.status });
    },
    async post(request) {
      try {
        const result = await service.post(await request.json());
        return json(result.body, { status: result.status });
      } catch {
        return json({ message: 'AI service offline' }, { status: 503 });
      }
    },
  };
}

export const financeAccountsController = createFinanceAccountsController();
