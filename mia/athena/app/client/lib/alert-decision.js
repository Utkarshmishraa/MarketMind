const ENTRY_SIGNALS = new Set(['BUY', 'BREAKOUT']);
const RISK_SIGNALS = new Set(['SELL', 'BREAKDOWN', 'HIGH RISK']);
const WAIT_SIGNALS = new Set([
  'BUY WATCH',
  'WATCH',
  'SUPPORT REACHED',
  'RESISTANCE REACHED',
  'AVERAGE WATCH',
  'BOOK PROFIT WATCH',
  'NEWS ALERT',
  'RESULT ALERT',
]);

const SEVERITY_WEIGHT = {
  critical: 30,
  high: 20,
  medium: 10,
  low: 0,
};

export const ALERT_DECISIONS = {
  investigate: {
    label: 'Investigate now',
    shortLabel: 'Investigate',
    color: '#54d18a',
    border: 'rgba(84,209,138,0.45)',
    background: 'rgba(84,209,138,0.10)',
    order: 3,
  },
  wait: {
    label: 'Wait for confirmation',
    shortLabel: 'Wait',
    color: '#fbbf24',
    border: 'rgba(251,191,36,0.45)',
    background: 'rgba(251,191,36,0.09)',
    order: 2,
  },
  skip: {
    label: 'Skip for now',
    shortLabel: 'Skip',
    color: '#94a3b8',
    border: 'rgba(148,163,184,0.35)',
    background: 'rgba(148,163,184,0.08)',
    order: 1,
  },
};

export function normalizeAlertConfidence(value) {
  const numeric = Number(value || 0);
  if (!Number.isFinite(numeric)) return 0;
  return Math.max(0, Math.min(1, numeric > 1 ? numeric / 100 : numeric));
}

export function extractAlertTrend(message) {
  const match = String(message || '').match(/Trend:\s*([A-Z_]+)/i);
  return match ? match[1].toUpperCase() : '';
}

export function resolveAlertState(alert) {
  const hasCurrentState = Boolean(alert?.currentSignal);
  return {
    signal: String((hasCurrentState ? alert.currentSignal : alert?.signal) || 'WATCH').toUpperCase(),
    confidence: normalizeAlertConfidence(
      hasCurrentState ? alert?.currentConfidence : alert?.confidence
    ),
    historicalSignal: String(alert?.signal || '').toUpperCase(),
    isInvalidated: Boolean(alert?.isInvalidated),
  };
}

function alertAgeHours(createdAt, now) {
  const timestamp = new Date(createdAt || '').getTime();
  if (!Number.isFinite(timestamp)) return 0;
  return Math.max(0, (now - timestamp) / 3_600_000);
}

export function classifyAlert(alert, now = Date.now()) {
  const { signal, confidence } = resolveAlertState(alert);
  const trend = extractAlertTrend(alert?.message);
  const ageHours = alertAgeHours(alert?.createdAt, now);
  let key = 'wait';
  let reason = 'The trigger needs more confirmation before it deserves attention.';

  if (alert?.isInvalidated) {
    key = 'wait';
    reason = `Stored ${String(alert.signal || 'alert').toUpperCase()} trigger is no longer current; latest analysis is ${signal || 'WATCH'}.`;
  } else if (ageHours > 24) {
    key = 'skip';
    reason = 'This real-time trigger is more than 24 hours old. Re-scan before using it.';
  } else if (RISK_SIGNALS.has(signal)) {
    if (confidence >= 0.75) {
      key = 'investigate';
      reason = 'Risk or exit trigger with strong confidence. Review affected holdings first.';
    } else {
      reason = 'Risk trigger is present, but confidence is not strong enough for immediate action.';
    }
  } else if (ENTRY_SIGNALS.has(signal)) {
    const trendAligned = trend === 'BULLISH' || trend === 'STRONG_BULLISH';
    const breakoutSignal = signal === 'BREAKOUT';
    if (confidence >= 0.75) {
      if (trendAligned || breakoutSignal) {
        key = 'investigate';
        reason = trendAligned
          ? 'Strong entry trigger with bullish trend alignment. Validate risk and fundamentals before acting.'
          : 'High-confidence breakout trigger. Validate risk and fundamentals before acting.';
      } else {
        key = 'wait';
        reason = 'Wait rather than chase: entry trigger is strong but trend is not bullish yet.';
      }
    } else if (confidence < 0.60) {
      key = 'skip';
      reason = 'Entry confidence is too weak to prioritize.';
    } else if (trendAligned) {
      key = 'investigate';
      reason = 'Moderate-confidence entry with confirmed bullish trend alignment. Review before acting.';
    } else {
      reason = 'Wait rather than chase: entry trigger confidence is moderate and trend is unconfirmed.';
    }
  } else if (WAIT_SIGNALS.has(signal)) {
    reason = 'This is an observation or early setup, not an actionable entry.';
  } else if (confidence < 0.55) {
    key = 'skip';
    reason = 'The alert has neither an actionable signal nor sufficient confidence.';
  }

  const decision = ALERT_DECISIONS[key];
  const severity = String(alert?.severity || 'low').toLowerCase();
  const priorityScore = (
    decision.order * 1_000
    + Math.round(confidence * 100)
    + (SEVERITY_WEIGHT[severity] || 0)
  );

  return {
    ...decision,
    key,
    reason,
    confidence,
    trend,
    priorityScore,
  };
}

export function rankAlerts(alerts, now = Date.now()) {
  return (Array.isArray(alerts) ? alerts : [])
    .map((alert) => ({ alert, decision: classifyAlert(alert, now) }))
    .sort((left, right) => {
      if (right.decision.priorityScore !== left.decision.priorityScore) {
        return right.decision.priorityScore - left.decision.priorityScore;
      }
      return new Date(right.alert.createdAt || 0).getTime() - new Date(left.alert.createdAt || 0).getTime();
    })
    .map((item, index) => ({ ...item, rank: index + 1 }));
}
