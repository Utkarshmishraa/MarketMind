import { serverBackend } from '@/lib/front-door.cjs';
import { RETRY_AFTER_S } from '@/lib/server/backend-unavailable.cjs';
import { insightRelayPath } from '@/components/market-insight/lib/relay-paths.js';
import {
  insightRelayBadBodyDto,
  insightRelayInvalidDto,
  insightRelayUnavailableDto,
  insightRelayUpstreamErrorDto,
} from './relay-dto';

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;
export type RelayAnswer = {status: number; body: unknown; headers?: Record<string, string>};
export function createMarketInsightRelayService({ backendUrl = () => serverBackend('market-data'), request = ((input, init) => fetch(input, init)) as Fetch }: {backendUrl?: () => string; request?: Fetch} = {}) {
  return {
    async get(segments: readonly string[], query: string): Promise<RelayAnswer> {
      const target = insightRelayPath(segments, query);
      if (!target) return { status: 404, body: insightRelayInvalidDto() };

      let response: Response;
      try {
        response = await request(`${backendUrl()}${target}`, {
          cache: 'no-store', signal: AbortSignal.timeout(20000), headers: { accept: 'application/json' },
        });
      } catch {
        // T-1627: the service did not answer (restarting or down): 503 + Retry-After, not a bad-gateway 502
        return { status: 503, body: insightRelayUnavailableDto(), headers: { 'Cache-Control': 'no-store', 'Retry-After': String(RETRY_AFTER_S) } };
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
