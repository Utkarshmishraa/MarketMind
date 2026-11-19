// T-3950 (phone, 17 Nov 2026: the floating "?" button sat over a row's date on News): a button that floats over a
// scrolling page always covers something. On a phone it steps out of the way while the reader scrolls down and returns
// as soon as they scroll up or are back at the top. Pure (tests/t3950-ask-away.test.js); the hook below only wires it.
import {useEffect, useState} from 'react';

/** Scroll distance that counts as a direction (smaller wobble changes nothing) and the top zone where it always shows (px, UI feel, not a market value). */
export const AWAY_STEP_PX = 8;
export const AWAY_TOP_PX = 32;

/** The next state {y, away} after a scroll to ``y``: away while scrolling down past the top zone, shown again on an upward
 *  scroll of at least a step or back in the top zone; a smaller move keeps both the state and the reference position. */
export function nextAway(state, y) {
  const prev = state || {y: 0, away: false};
  if (!Number.isFinite(y)) return prev;
  if (y <= AWAY_TOP_PX) return {y, away: false};
  const dy = y - prev.y;
  if (dy >= AWAY_STEP_PX) return {y, away: true};
  if (dy <= -AWAY_STEP_PX) return {y, away: false};
  return prev;
}

/** True while the page under the reader's finger scrolls down (any scroller of the page: the app scrolls inside its
 *  content area, not the document, so scroll is listened to in the capture phase). ``enabled`` false: never. */
export function useScrollAway(enabled = true) {
  const [away, setAway] = useState(false);
  useEffect(() => {
    if (!enabled || typeof document === 'undefined') { setAway(false); return undefined; }
    const states = new WeakMap();
    const onScroll = event => {
      const el = event.target;
      const y = el && typeof el.scrollTop === 'number' ? el.scrollTop : NaN;
      const next = nextAway(states.get(el), y);
      states.set(el, next);
      setAway(next.away);
    };
    document.addEventListener('scroll', onScroll, {capture: true, passive: true});
    return () => document.removeEventListener('scroll', onScroll, {capture: true});
  }, [enabled]);
  return enabled && away;
}
