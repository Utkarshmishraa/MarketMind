import { unavailableBody } from '@/lib/server/backend-unavailable.cjs';

// UI refinement OC2 (review of 16 Nov 2026: "not read: Not an Insight read path" on Direction by index): the words a
// screen shows when a read is not one the market data service tracks
export function insightRelayInvalidDto() {
  return { detail: 'Not tracked for this index', status: 'INVALID' };
}

/** T-1627: the one "not answering, retrying" body (lib/server/backend-unavailable.cjs) with the relay's provider. */
export function insightRelayUnavailableDto() {
  return { ...unavailableBody('market-data'), provider: 'KITE' };
}

export function insightRelayUpstreamErrorDto(body: {detail?: unknown; status?: unknown; provider?: unknown} | null | undefined, status: number) {
  const detail = body && typeof body.detail === 'string'
    ? (body.detail as string)
    : `Insight data service returned HTTP ${status}`;
  return { detail, status: body?.status, provider: body?.provider };
}

export function insightRelayBadBodyDto() {
  return { detail: 'Insight data service returned non-JSON' };
}
