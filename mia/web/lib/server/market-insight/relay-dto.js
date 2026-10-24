import { unavailableBody } from '@/lib/server/backend-unavailable.cjs';

export function insightRelayInvalidDto() {
  return { detail: 'Not an Insight read path', status: 'INVALID' };
}

/** T-1627: the one "not answering, retrying" body (lib/server/backend-unavailable.cjs) with the relay's provider. */
export function insightRelayUnavailableDto() {
  return { ...unavailableBody('insightData'), provider: 'KITE' };
}

export function insightRelayUpstreamErrorDto(body, status) {
  const detail = body && typeof body.detail === 'string'
    ? body.detail
    : `Insight data service returned HTTP ${status}`;
  return { detail, status: body?.status, provider: body?.provider };
}

export function insightRelayBadBodyDto() {
  return { detail: 'Insight data service returned non-JSON' };
}
