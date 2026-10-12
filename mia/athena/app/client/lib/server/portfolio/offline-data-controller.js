import { NextResponse } from 'next/server';
import { offlineDataRequestDto } from './offline-data-dto.js';
import { offlineDataService } from './offline-data-service.server.js';

export function createOfflineDataController(service = offlineDataService, json = NextResponse.json) {
  return {
    async get(request) {
      const result = await service.get(offlineDataRequestDto(request));
      return json(result.body, { status: result.status });
    },
  };
}

export const offlineDataController = createOfflineDataController();
