const INTERVAL_SECONDS = {
  '1minute': 60, '2minute': 120, '3minute': 180, '5minute': 300,
  '10minute': 600, '15minute': 900, '30minute': 1800, '60minute': 3600,
};

export const liveIntervalSeconds = timeframe => INTERVAL_SECONDS[timeframe] || null;

export function liveBucketTime(epochSeconds, intervalSeconds) {
  const IST_OFFSET_SECONDS = 19_800;
  const local = epochSeconds + IST_OFFSET_SECONDS;
  const localDayStart = Math.floor(local / 86_400) * 86_400;
  const sessionAnchor = localDayStart + 9 * 3_600 + 15 * 60 - IST_OFFSET_SECONDS;
  return sessionAnchor + Math.floor((epochSeconds - sessionAnchor) / intervalSeconds) * intervalSeconds;
}

/** Build the current in-progress bar from Kite ticks; closed history remains the indicator input. */
export function nextLiveCandle(previous, tick, intervalSeconds, history = []) {
  const price = Number(tick?.ltp);
  const at = Number(tick?.at);
  if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(at) || !Number.isFinite(intervalSeconds) || intervalSeconds <= 0) return previous;
  const time = liveBucketTime(at, intervalSeconds);
  const lastClosed = Array.isArray(history) ? history.at(-1) : null;
  if (lastClosed && Number(lastClosed.time) > time) return previous;
  if (previous && Number(previous.time) > time) return previous;
  if (previous?.time === time) return { ...previous, high: Math.max(previous.high, price), low: Math.min(previous.low, price), close: price };
  if (lastClosed && Number(lastClosed.time) === time) return { ...lastClosed, high: Math.max(Number(lastClosed.high), price), low: Math.min(Number(lastClosed.low), price), close: price };
  return { time, open: price, high: price, low: price, close: price };
}
