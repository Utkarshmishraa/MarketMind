export const CLOSED_OPEN_KEY = 'mia.personalTradesV1.closedOpen';

export function readClosedOpen(storage) {
  try {
    const value = (storage === undefined ? window.localStorage : storage)?.getItem(CLOSED_OPEN_KEY);
    return value === 'true' ? true : value === 'false' ? false : null;
  } catch { return null; }
}

export function writeClosedOpen(open, storage) {
  try { (storage === undefined ? window.localStorage : storage)?.setItem(CLOSED_OPEN_KEY, open ? 'true' : 'false'); return true; }
  catch { return false; }
}

export function defaultClosedOpen(saved, hasOpenPositions, positionsLoaded) {
  return saved === null ? Boolean(positionsLoaded && !hasOpenPositions) : saved;
}
