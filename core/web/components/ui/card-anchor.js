'use client';
// T-3404 / T-3409: an old tab's address lands on its new page with the card's id after # (Backtest:
// components/backtesting/backtest-routes.js; System: components/system/system-tabs.jsx). Once the card named by the hash
// is drawn (`ready` changes as cards arrive: a flag or the number of cards drawn), it is scrolled into view, once; a
// later same-page link to a card (#jobs-chain) scrolls to it too. Presentation only.
import {useEffect, useRef} from 'react';

/** The card id in a location hash ("#my-strategies" -> "my-strategies"), or '' when it is not a plain card id. */
export const hashCard = hash => (/^#[a-z0-9-]{1,60}$/.test(String(hash || '')) ? String(hash).slice(1) : '');

const scrollToCard = id => {
  const el = id ? document.querySelector(`[data-card="${id}"]`) : null;
  if (el) el.scrollIntoView({block: 'start'});
  return Boolean(el);
};

export function useCardAnchor(ready) {
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !ready || typeof window === 'undefined') return;
    if (scrollToCard(hashCard(window.location.hash))) done.current = true;
  }, [ready]);
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const onHash = () => scrollToCard(hashCard(window.location.hash));
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
}
