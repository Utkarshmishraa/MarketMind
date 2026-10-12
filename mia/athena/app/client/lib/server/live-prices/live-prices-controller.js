import { NextResponse } from 'next/server';
import { livePricesService } from './live-prices-service.server.js';

export function createLivePricesController(service = livePricesService) {
  return {
    async get(request) {
      const result = await service.get(request);
      return NextResponse.json(result.body, {
        status: result.status,
        headers: { 'Cache-Control': 'no-store' },
      });
    },
  };
}

export const livePricesController = createLivePricesController();
