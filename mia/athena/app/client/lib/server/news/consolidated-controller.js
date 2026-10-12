import { NextResponse } from 'next/server';
import { consolidatedNewsService } from './consolidated-service.server.js';

export function createConsolidatedNewsController(service = consolidatedNewsService) {
  return {
    async get(request) {
      const query = new URL(request.url).search || '';
      const result = await service.get(query);
      return NextResponse.json(result.body, { status: result.status });
    },
  };
}

export const consolidatedNewsController = createConsolidatedNewsController();
