import { jsonResponse } from '../json-response.server.js';
import { marketInsightRelayService } from './relay-service.server.js';

export function createMarketInsightRelayController(service = marketInsightRelayService) {
  return {
    async get(request, context) {
      const params = await context?.params;
      const segments = Array.isArray(params?.path) ? params.path : [];
      const query = new URL(request.url).search;
      const result = await service.get(segments, query);
      return jsonResponse(request, result.body, { status: result.status, headers: result.headers });   // T-1283: gzipped
    },
  };
}

export const marketInsightRelayController = createMarketInsightRelayController();
