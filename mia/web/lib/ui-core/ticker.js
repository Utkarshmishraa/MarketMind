// T-2116 (owner 29 Oct 2026): the index part of the market strip under the header. One rule for every page and width:
// static when the row fits; when it does not, it moves by itself (a loop of two copies, layout.json ticker.pxPerSec,
// paused on hover, focus or touch); with prefers-reduced-motion it never moves and the user scrolls it sideways.
// Pure: the shell's MarketPanel measures and asks; tests/t2116-rail.test.js checks it.

/** 'static' (fits) | 'marquee' (moves by itself) | 'scroll' (does not fit, reduced motion: the user scrolls). */
export function tickerMode({trackW, viewW, reducedMotion = false}) {
  const track = Number(trackW) || 0, view = Number(viewW) || 0;
  if (!view || track <= view + 1) return 'static';
  return reducedMotion ? 'scroll' : 'marquee';
}

/** Seconds for one loop of the moving row (one copy plus the gap), never under ticker.minSeconds. */
export function tickerSeconds(trackW, ticker) {   // ticker = layout.json ticker (passed in: ui-core imports nothing outside)
  const distance = (Number(trackW) || 0) + ticker.gap;
  return Math.max(ticker.minSeconds, Math.round((distance / ticker.pxPerSec) * 10) / 10);
}
