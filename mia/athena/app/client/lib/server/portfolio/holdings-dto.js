const HOLDING_FIELDS = [
  'symbol', 'quantity', 'avgPrice', 'ltp', 'pnl', 'dayChangePct', 'sector', 'exchange',
  'instrumentToken', 'isin', 'companyName',
];

export function holdingsRequestDto(request) {
  const url = new URL(request.url);
  const portfolio = url.searchParams.get('portfolio') || 'utkarsh';
  const path = `/zerodha/holdings?portfolio=${encodeURIComponent(portfolio)}`;
  const source = request.headers;
  const headers = new Headers();
  const requestId = source.get('x-request-id');
  const correlationId = source.get('x-correlation-id');
  const page = source.get('x-client-page') || (() => {
    try {
      const referrer = source.get('referer');
      return referrer ? new URL(referrer).pathname : '-';
    } catch {
      return '-';
    }
  })();
  const action = source.get('x-client-action') || `GET /api${path}`;
  if (requestId) headers.set('x-request-id', requestId);
  if (correlationId) headers.set('x-correlation-id', correlationId);
  if (page) headers.set('x-client-page', page);
  if (action) headers.set('x-client-action', action);
  return { portfolio, path, headers, requestId: requestId || '-' };
}

export function holdingsResponseDto(value) {
  if (!Array.isArray(value)) throw new TypeError('Invalid holdings response');
  return value.map((holding) => {
    if (!holding || typeof holding !== 'object' || Array.isArray(holding)) return {};
    return Object.fromEntries(HOLDING_FIELDS
      .filter((field) => Object.hasOwn(holding, field))
      .map((field) => [field, holding[field]]));
  });
}

export function holdingsFailureDto(detail, fallback = 'Holdings unavailable') {
  return { detail: typeof detail === 'string' && detail ? detail : fallback };
}
