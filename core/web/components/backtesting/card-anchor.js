'use client';
// T-3404: an old Backtest tab's address lands on its new page with the card's id after # (./backtest-routes OLD_TABS).
// Once the page's cards are drawn (`ready`), the card named by the hash is scrolled into view, once. Presentation only.
import {useEffect, useRef} from 'react';

/** The card id in a location hash ("#my-strategies" -> "my-strategies"), or '' when it is not a plain card id. */
export const hashCard = hash => (/^#[a-z0-9-]{1,60}$/.test(String(hash || '')) ? String(hash).slice(1) : '');

export function useCardAnchor(ready) {
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !ready || typeof window === 'undefined') return;
    const id = hashCard(window.location.hash);
    if (!id) return;
    const el = document.querySelector(`[data-card="${id}"]`);
    if (!el) return;
    done.current = true;
    el.scrollIntoView({block: 'start'});
  }, [ready]);
}
