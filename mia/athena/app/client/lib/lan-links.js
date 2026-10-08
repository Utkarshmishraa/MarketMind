// LAN-safe links (user direction 8 Oct 2026, review point 2). 127.0.0.1 means "this same computer": correct for
// server-side calls, wrong for a link the BROWSER opens, because on a phone it is the phone itself. Over home Wi-Fi
// (read-only LAN access, T-380) only the MIA gateway port is reachable: Project Insight (:4173) and AIAD (:3100) are
// deliberately closed (T-381), and the gateway proxies neither. So a link to them is offered only on this PC; on the LAN
// the caller hides it or points to MIA's own same-origin page (Insight -> /market-insight, the native read-only relay).
import {useEffect, useState} from 'react';
import {isLoopbackHostname} from './backend-transport';
import {aiadKnowledgeUrl} from './aiad';

// 127.0.0.1 rather than localhost: Windows browsers may try IPv6 first, which WSL does not serve (as lib/aiad.js).
export const INSIGHT_PC_URL = 'http://127.0.0.1:4173';
// MIA's native Insight page (T-387), served by this origin and therefore reachable through the LAN gateway.
export const INSIGHT_LAN_PATH = '/market-insight';

/** True only when the page was opened on this PC (loopback host). Unknown location (server render) is not this PC. */
export const onThisPc = (location) => Boolean(location) && isLoopbackHostname(location.hostname);

/** The original Insight UI, or null when this browser cannot reach it (any non-loopback host). */
export function insightUrl(location, explicit = process.env.NEXT_PUBLIC_INSIGHT_URL || '') {
  if (!onThisPc(location)) return null;
  return String(explicit || INSIGHT_PC_URL).replace(/\/$/, '');
}

/** An AIAD Knowledge link for this browser, or null on the LAN (AIAD is not offered over home Wi-Fi, T-231). */
export function aiadLinkFor(location, symbol = '') {
  return onThisPc(location) ? aiadKnowledgeUrl(symbol) : null;
}

/** null until mounted (server render and first paint offer no PC-only link), then true on this PC, false elsewhere. */
export function useOnThisPc() {
  const [local, setLocal] = useState(null);
  useEffect(() => setLocal(onThisPc(window.location)), []);
  return local;
}
