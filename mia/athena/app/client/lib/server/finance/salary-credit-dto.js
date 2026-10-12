const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const finiteNumber = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
const text = value => typeof value === 'string' ? value : null;

const BUCKETS = new Set(['essentials', 'emergency_fund', 'investment', 'buffer']);

function insightCardDto(value) {
  if (!isRecord(value)) return null;
  const detail = isRecord(value.detail) ? value.detail : null;
  return {
    id: text(value.id),
    moduleTag: value.moduleTag === 'finance' ? 'finance' : null,
    title: text(value.title),
    summary: text(value.summary),
    summaryParts: Array.isArray(value.summaryParts) ? value.summaryParts.filter(item => typeof item === 'string') : [],
    confidence: finiteNumber(value.confidence),
    sourceCount: Number.isInteger(value.sourceCount) ? value.sourceCount : null,
    timestamp: text(value.timestamp),
    detail: detail ? {
      accountId: text(detail.accountId),
      allocationSummary: text(detail.allocationSummary),
      forecastWindowDays: Number.isInteger(detail.forecastWindowDays) ? detail.forecastWindowDays : null,
      forecastDelta: finiteNumber(detail.forecastDelta),
    } : null,
  };
}

export function salaryCreditRequestDto(value) {
  if (!isRecord(value)) return {};
  const result = {};
  if (typeof value.accountId === 'string') result.accountId = value.accountId;
  if (finiteNumber(value.amount) !== null) result.amount = value.amount;
  if (typeof value.postedAt === 'string') result.postedAt = value.postedAt;
  if (typeof value.note === 'string') result.note = value.note;
  return result;
}

export function allocationRecommendationDto(value) {
  if (!isRecord(value)) return {};
  const buckets = Array.isArray(value.buckets) ? value.buckets.flatMap(bucket => {
    if (!isRecord(bucket) || !BUCKETS.has(bucket.bucket)) return [];
    return [{ bucket: bucket.bucket, amount: finiteNumber(bucket.amount), ratio: finiteNumber(bucket.ratio) }];
  }) : [];
  return {
    accountId: text(value.accountId),
    salaryAmount: finiteNumber(value.salaryAmount),
    currency: text(value.currency),
    buckets,
    explanationCard: insightCardDto(value.explanationCard),
  };
}

export function salaryCreditErrorDto(value) {
  if (!isRecord(value)) return { message: 'AI service unavailable' };
  const message = typeof value.message === 'string' ? value.message : null;
  const detail = typeof value.detail === 'string' ? value.detail : null;
  if (message) return { message };
  if (detail) return { detail };
  return { message: 'AI service unavailable' };
}
