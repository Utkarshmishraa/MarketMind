function defaultFormatPrice(value) {
  if (value == null || Number.isNaN(Number(value))) return '—';
  return `₹${Number(value).toFixed(2)}`;
}

function normalizeCode(value) {
  return String(value || '').trim().toUpperCase();
}

function notHeldViewLabel(recommendation) {
  return {
    ADD_AGGRESSIVE: 'BUY CANDIDATE',
    ADD_ON_DIPS: 'BUY ON PULLBACK',
    HOLD: 'WAIT FOR ENTRY',
    HOLD_WITH_STOP: 'WATCH',
    BOOK_PARTIAL: 'AVOID CHASING',
    EXIT: 'SKIP',
    ROTATE: 'SKIP',
  }[recommendation] || null;
}

export function formatDecisionRange(range, formatPrice = defaultFormatPrice) {
  if (!range) return null;
  const low = Number(range.low);
  const high = Number(range.high);
  if (!Number.isFinite(low) || !Number.isFinite(high)) return null;
  return `${formatPrice(low)} – ${formatPrice(high)}`;
}

export function resolveInvestmentView(positionDecision, hasActivePosition) {
  const recommendation = normalizeCode(positionDecision?.recommendation);
  if (!recommendation) return 'Not available';
  if (!hasActivePosition) {
    return notHeldViewLabel(recommendation) || positionDecision?.recommendationLabel || recommendation.replaceAll('_', ' ');
  }
  return positionDecision?.recommendationLabel || recommendation.replaceAll('_', ' ');
}

export function resolveEntryMetric({ hasActivePosition, positionDecision, plan, formatPrice = defaultFormatPrice }) {
  if (hasActivePosition) {
    return { label: 'Manage level', value: 'Use position levels' };
  }

  const setupEntry = formatDecisionRange(plan?.aggressiveEntry, formatPrice);
  const preferredPullback = formatDecisionRange(positionDecision?.addMoreZone, formatPrice)
    || formatDecisionRange(plan?.conservativeEntry, formatPrice);

  if (setupEntry && preferredPullback && setupEntry !== preferredPullback) {
    return { label: 'Setup entry', value: setupEntry };
  }
  if (preferredPullback) {
    return { label: 'Preferred entry', value: preferredPullback };
  }
  if (setupEntry) {
    return { label: 'Setup entry', value: setupEntry };
  }
  return { label: 'Preferred entry', value: 'Wait for validated levels' };
}

export function resolvePortfolioAction({ positionDecision, technicalSignal, plan, hasActivePosition, formatPrice = defaultFormatPrice }) {
  const recommendation = normalizeCode(positionDecision?.recommendation);
  const signal = normalizeCode(technicalSignal || 'WATCH');
  const preferredPullback = formatDecisionRange(positionDecision?.addMoreZone, formatPrice)
    || formatDecisionRange(plan?.conservativeEntry, formatPrice);
  const setupEntry = formatDecisionRange(plan?.aggressiveEntry, formatPrice);

  if (hasActivePosition && recommendation) {
    return {
      label: positionDecision?.recommendationLabel || recommendation.replaceAll('_', ' '),
      note: positionDecision?.suggestedAction || 'Decision derived from the current position context.',
    };
  }

  switch (recommendation) {
    case 'ADD_ON_DIPS':
    case 'HOLD':
      return preferredPullback
        ? {
            label: 'WAIT FOR PULLBACK',
            note: `The technical trend is bullish, but a pullback into ${preferredPullback} offers a better risk/reward before initiating a position.`,
          }
        : {
            label: 'WATCH',
            note: positionDecision?.suggestedAction || 'The setup is constructive, but wait for a lower-risk entry before initiating.',
          };
    case 'ADD_AGGRESSIVE':
      return {
        label: setupEntry ? 'BUY BREAKOUT' : 'BUY CANDIDATE',
        note: setupEntry
          ? `Momentum supports a breakout continuation setup around ${setupEntry}. Enter only if the move stays confirmed and risk is sized to the stop.`
          : (positionDecision?.suggestedAction || 'Momentum supports a fresh entry, but risk should still be staged carefully.'),
      };
    case 'HOLD_WITH_STOP':
      return {
        label: 'WATCH',
        note: positionDecision?.suggestedAction || 'The setup is not clean enough for a fresh entry right now.',
      };
    case 'BOOK_PARTIAL':
      return {
        label: 'AVOID CHASING',
        note: positionDecision?.suggestedAction || 'The move is extended. Wait for price to reset before considering an entry.',
      };
    case 'EXIT':
    case 'ROTATE':
      return {
        label: 'SKIP',
        note: positionDecision?.suggestedAction || 'This setup does not justify allocating fresh capital right now.',
      };
    default:
      if (signal === 'BUY' || signal === 'BREAKOUT') {
        return preferredPullback
          ? {
              label: 'WAIT FOR PULLBACK',
              note: `Technical momentum is positive, but initiating closer to ${preferredPullback} improves risk/reward.`,
            }
          : { label: 'WATCH', note: 'Technical momentum is positive, but the portfolio-aware entry plan is not ready yet.' };
      }
      if (signal === 'SELL' || signal === 'BREAKDOWN') {
        return { label: 'SKIP', note: 'Technical weakness does not support opening a new position.' };
      }
      return { label: 'WATCH', note: 'Wait for stronger evidence before acting.' };
  }
}
