import { NextResponse } from 'next/server';
import { stockDeepDiveService } from './deep-dive-service.server.js';

export function createStockDeepDiveController(service = stockDeepDiveService) {
  return {
    async get(request, context) {
      const params = await context?.params;
      const query = new URL(request.url).search || '';
      const result = await service.get(params?.ticker, query);
      return NextResponse.json(result.body, { status: result.status });
    },
  };
}

export const stockDeepDiveController = createStockDeepDiveController();
