import { NextResponse } from 'next/server';
import {
  tickerUniverseRequestDto,
  tickerUniverseResponseDto,
  tickerUniverseSyncErrorDto,
} from './universe-dto.js';
import { tickerUniverseService } from './universe-service.server.js';

export function createTickerUniverseController(service = tickerUniverseService) {
  return {
    async getUniverse(request) {
      const result = await service.getUniverse(request);
      return NextResponse.json(tickerUniverseResponseDto(result.data), { status: result.status });
    },

    async syncUniverse(request) {
      const body = await request.json().catch(() => ({}));
      const input = tickerUniverseRequestDto(body);
      try {
        const result = await service.syncUniverse(request, input);
        return NextResponse.json(tickerUniverseResponseDto(result.data), { status: result.status });
      } catch (error) {
        return NextResponse.json(tickerUniverseSyncErrorDto(error), { status: 503 });
      }
    },
  };
}

export const tickerUniverseController = createTickerUniverseController();
