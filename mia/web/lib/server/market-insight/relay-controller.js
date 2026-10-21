import { NextResponse } from 'next/server';
import { marketInsightRelayService } from './relay-service.server.js';

export function createMarketInsightRelayController(service = marketInsightRelayService) {
  return {
    async get(request, context) {
      const params = await context?.params;
      const segments = Array.isArray(params?.path) ? params.path : [];
      const query = new URL(request.url).search;
      const result = await service.get(segments, query);
      return NextResponse.json(result.body, { status: result.status, headers: result.headers });
    },
  };
}

export const marketInsightRelayController = createMarketInsightRelayController();
