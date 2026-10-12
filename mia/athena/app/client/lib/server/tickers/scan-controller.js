import { NextResponse } from 'next/server';
import {
  tickerScanRunRequestDto,
  tickerScanTimeoutDto,
  tickerScanUnavailableDto,
} from './scan-dto.js';
import { tickerScanService } from './scan-service.server.js';

export function createTickerScanController(service = tickerScanService) {
  return {
    async getStatus(request) {
      const result = await service.getStatus(request);
      return NextResponse.json(result.data, { status: result.status });
    },

    async run(request) {
      try {
        const body = await request.json().catch(() => ({}));
        const input = tickerScanRunRequestDto(body);
        const result = await service.run(request, input);
        return NextResponse.json(result.data, { status: result.status });
      } catch (error) {
        if (error instanceof Error && error.message === 'backend timeout') {
          return NextResponse.json(tickerScanTimeoutDto(), { status: 202 });
        }
        return NextResponse.json(tickerScanUnavailableDto(error), { status: 503 });
      }
    },
  };
}

export const tickerScanController = createTickerScanController();
