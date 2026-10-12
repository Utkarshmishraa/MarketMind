import { NextResponse } from 'next/server';
import { marketInsightContextService } from './context-service.server.js';

export function createMarketInsightContextController(service = marketInsightContextService) {
  return {
    async get() {
      const body = await service.get();
      return NextResponse.json(body, { status: 200, headers: { 'Cache-Control': 'no-store' } });
    },
  };
}

export const marketInsightContextController = createMarketInsightContextController();
