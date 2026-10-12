import { NextResponse } from 'next/server';
import { candleReportRequestDto } from './candle-report-dto.js';
import { candleReportService } from './candle-report-service.server.js';

export function createCandleReportController(service = candleReportService, json = NextResponse.json) {
  return {
    async get(request) {
      const result = await service.get(candleReportRequestDto(request));
      return json(result.body, { status: result.status });
    },
  };
}

export const candleReportController = createCandleReportController();
