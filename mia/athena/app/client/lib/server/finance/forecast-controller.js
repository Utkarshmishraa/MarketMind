import { NextResponse } from 'next/server';
import { financeForecastService } from './forecast-service.server.js';

export function createFinanceForecastController(service = financeForecastService) {
  return {
    async get() {
      const result = await service.get();
      return NextResponse.json(result.body, { status: result.status });
    },
  };
}

export const financeForecastController = createFinanceForecastController();
