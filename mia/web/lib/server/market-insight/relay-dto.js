export function insightRelayInvalidDto() {
  return { detail: 'Not an Insight read path', status: 'INVALID' };
}

export function insightRelayUnavailableDto() {
  return { detail: 'MIA Insight data service (:8004) unavailable', status: 'UNAVAILABLE', provider: 'KITE' };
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
