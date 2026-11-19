'use client';
// T-4193 (live 19 Nov 2026: one Option chain tab read about 99 times a minute, 121 market-data reads in 122 s, more than
// the 64 a minute before the T-4000 fix): the always-open tables, charts and tools at the foot of the page each polled
// their own reads whether or not anyone could see them. A section wrapped in OnScreenPolling reads once when it mounts and
// then polls only while it is on screen (or within a screen's height of it); when it comes back into view it reads again
// at once if its last answer is older than one period. Reads outside the gate (the cards at the top) are not touched, and
// the 15 s cadence of T-4000 stays the one cadence. Without IntersectionObserver (a test, an old browser) the gate stays open.
import {createContext, useContext, useEffect, useRef, useState} from 'react';

/** true = the reads under this provider may poll; false = they keep their last answer and wait. */
export const PollGateContext = createContext(true);
export const usePollAllowed = () => useContext(PollGateContext);

/** How far outside the screen a section still counts as on screen (so its answer is fresh when it scrolls in). */
export const ON_SCREEN_MARGIN = '400px 0px';

export function OnScreenPolling({children, className = undefined, margin = ON_SCREEN_MARGIN, ...rest}) {
  const ref = useRef(null);
  const [near, setNear] = useState(true);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) setNear(entry.isIntersecting);
    }, {rootMargin: margin});
    observer.observe(el);
    return () => observer.disconnect();
  }, [margin]);
  return <PollGateContext.Provider value={near}><div ref={ref} className={className} data-polling={near ? 'on' : 'paused'} {...rest}>{children}</div></PollGateContext.Provider>;
}
