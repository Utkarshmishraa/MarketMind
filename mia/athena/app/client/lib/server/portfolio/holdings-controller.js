import { NextResponse } from 'next/server';
import { holdingsRequestDto } from './holdings-dto.js';
import { holdingsService } from './holdings-service.server.js';

export function createHoldingsController(service = holdingsService, json = NextResponse.json) {
  return {
    async get(request) {
      const result = await service.get(holdingsRequestDto(request));
      const response = json(result.body, { status: result.status });
      if (result.source) response.headers.set('X-Holdings-Source', result.source);
      if (result.syncedAt) response.headers.set('X-Holdings-Synced-At', result.syncedAt);
      return response;
    },
  };
}

export const holdingsController = createHoldingsController();
