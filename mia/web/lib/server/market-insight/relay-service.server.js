import { serverBackend } from '@/lib/server-backends.js';
import { insightRelayPath } from '@/components/market-insight/lib/relay-paths.js';
import {
  insightRelayBadBodyDto,
  insightRelayInvalidDto,
  insightRelayUnavailableDto,
  insightRelayUpstreamErrorDto,
} from './relay-dto.js';

export function createMarketInsightRelayService({ backendUrl = () => serverBackend('insightData'), request = (...args) => fetch(...args) } = {}) {
  return {
    async get(segments, query) {
      const target = insightRelayPath(segments, query);
      if (!target) return { status: 404, body: insightRelayInvalidDto() };

      let response;
      try {
        response = await request(`${backendUrl()}${target}`, {
          cache: 'no-store', signal: AbortSignal.timeout(20000), headers: { accept: 'application/json' },
        });
      } catch {
        return { status: 502, body: insightRelayUnavailableDto(), headers: { 'Cache-Control': 'no-store' } };
      }

      const body = await response.json().catch(() => null);
      if (!response.ok) {
        return {
          status: response.status,
          body: insightRelayUpstreamErrorDto(body, response.status),
          headers: { 'Cache-Control': 'no-store' },
        };
      }
      if (!body || typeof body !== 'object') {
        return { status: 502, body: insightRelayBadBodyDto() };
      }
      // T-1137: on the dev stack's live mirror every answer says where it came from (honest data)
      if (String(process.env.MARKETMIND_MARKET_SOURCE || '') === 'mirror') {
        return { status: 200, body: { ...body, data_source: 'MIRRORED FROM PRODUCTION (read-only)' }, headers: { 'Cache-Control': 'no-store', 'X-MarketMind-Source': 'mirror' } };
      }
      return { status: 200, body, headers: { 'Cache-Control': 'no-store' } };
    },
  };
}

export const marketInsightRelayService = createMarketInsightRelayService();
