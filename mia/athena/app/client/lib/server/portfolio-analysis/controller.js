import { NextResponse } from 'next/server';
import { portfolioAnalysisService } from './service.server.js';

export function createPortfolioAnalysisController(service = portfolioAnalysisService) {
  return {
    async get(request) {
      const result = await service.get(new URL(request.url).search || '', request);
      return NextResponse.json(result.body, { status: result.status });
    },
  };
}

export const portfolioAnalysisController = createPortfolioAnalysisController();
