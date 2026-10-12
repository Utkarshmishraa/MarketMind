import { NextResponse } from 'next/server';
import { financeTransactionsService } from './transactions-service.server.js';

export function createFinanceTransactionsController(service = financeTransactionsService, json = NextResponse.json) {
  return {
    async get(request) {
      const accountId = new URL(request.url).searchParams.get('account_id');
      const result = await service.get(accountId);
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

export const financeTransactionsController = createFinanceTransactionsController();
