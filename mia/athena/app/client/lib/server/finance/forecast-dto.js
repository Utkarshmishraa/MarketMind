const OFFLINE_FORECAST = Object.freeze({
  accounts: [],
  totalBalance: 0,
  forecastWindowDays: 30,
  forecastedBalance: 0,
  projectedSavings: 0,
  explanationCard: null,
  offline: true,
});

function record(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
}

function numberOrNull(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function textOrNull(value) {
  return typeof value === 'string' ? value : null;
}

function insightCardDto(value) {
  const card = record(value);
  if (!card) return null;
  const detail = record(card.detail);
  return {
    id: textOrNull(card.id),
    moduleTag: card.moduleTag === 'finance' ? 'finance' : null,
    title: textOrNull(card.title),
    summary: textOrNull(card.summary),
    summaryParts: Array.isArray(card.summaryParts) ? card.summaryParts.filter(part => typeof part === 'string') : [],
    confidence: numberOrNull(card.confidence),
    sourceCount: Number.isInteger(card.sourceCount) ? card.sourceCount : null,
    timestamp: textOrNull(card.timestamp),
    detail: detail ? {
      accountId: textOrNull(detail.accountId),
      allocationSummary: textOrNull(detail.allocationSummary),
      forecastWindowDays: Number.isInteger(detail.forecastWindowDays) ? detail.forecastWindowDays : null,
      forecastDelta: numberOrNull(detail.forecastDelta),
    } : null,
  };
}

function forecastAccountDto(value) {
  const account = record(value);
  if (!account) return null;
  const points = Array.isArray(account.points) ? account.points.map(point => {
    const item = record(point);
    return item ? { date: textOrNull(item.date), projectedBalance: numberOrNull(item.projectedBalance) } : null;
  }).filter(Boolean) : [];
  return { accountId: textOrNull(account.accountId), points };
}

export function financeForecastOfflineDto() {
  return { ...OFFLINE_FORECAST };
}

export function financeForecastResponseDto(payload) {
  const body = record(payload);
  if (!body) return financeForecastOfflineDto();
  if (body.offline === true) return financeForecastOfflineDto();

  const allowed = {};
  if (typeof body.currency === 'string') allowed.currency = body.currency;
  if (Array.isArray(body.accounts)) allowed.accounts = body.accounts.map(forecastAccountDto).filter(Boolean);
  if (Object.prototype.hasOwnProperty.call(body, 'explanationCard')) allowed.explanationCard = insightCardDto(body.explanationCard);
  if (typeof body.detail === 'string') allowed.detail = body.detail;
  if (typeof body.message === 'string') allowed.message = body.message;
  return allowed;
}
