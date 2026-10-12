import { NextResponse } from 'next/server';
import { financeSalaryCreditService } from './salary-credit-service.server.js';

export function createFinanceSalaryCreditController(service = financeSalaryCreditService, json = NextResponse.json) {
  return {
    async post(request) {
      try {
        const result = await service.post(await request.json());
        return json(result.body, { status: result.status });
      } catch {
        return json({ message: 'AI service unavailable' }, { status: 502 });
      }
    },
  };
}

export const financeSalaryCreditController = createFinanceSalaryCreditController();
