import { NextResponse } from 'next/server';
import { tickerAnalysisService } from './analysis-service.server.js';

export function createTickerAnalysisController(service = tickerAnalysisService) {
  return {
    async get(request, context) {
      const params = await context?.params;
      const result = await service.get(params?.symbol, new URL(request.url).search || '');
      return NextResponse.json(result.body, { status: result.status });
    },
  };
}

export const tickerAnalysisController = createTickerAnalysisController();
