import { jsonResponse } from '../json-response.server';
import { marketInsightRelayService, type RelayAnswer } from './relay-service.server';

type RouteContext = {params?: Promise<{path?: unknown}> | {path?: unknown}} | null | undefined;
export function createMarketInsightRelayController(service: {get: (segments: string[], query: string) => Promise<RelayAnswer>} = marketInsightRelayService) {
  return {
    async get(request: Request, context: RouteContext) {
      const params = await context?.params;
      const segments: string[] = Array.isArray(params?.path) ? params.path : [];
      const query = new URL(request.url).search;
      const result = await service.get(segments, query);
      return jsonResponse(request, result.body, { status: result.status, headers: result.headers });   // T-1283: gzipped
    },
  };
}

export const marketInsightRelayController = createMarketInsightRelayController();
