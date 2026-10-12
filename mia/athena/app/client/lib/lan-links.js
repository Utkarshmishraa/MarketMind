// LAN-safe links (user direction 8 Oct 2026, review point 2). 127.0.0.1 means "this same computer": correct for
// server-side calls, wrong for a link the BROWSER opens, because on a phone it is the phone itself. Over home Wi-Fi
// (read-only LAN access, T-380) only the MIA gateway port is reachable: Project Insight (:4173) and AIAD (:3100) are
// deliberately closed (T-381), and the gateway proxies neither. AIAD links are offered only on this PC; Market Insight
// is a single same-origin page.
import {useEffect, useState} from 'react';
import {isLoopbackHostname} from './backend-transport';
import {aiadKnowledgeUrl} from './aiad';

/** True only when the page was opened on this PC (loopback host). Unknown location (server render) is not this PC. */
export const onThisPc = (location) => Boolean(location) && isLoopbackHostname(location.hostname);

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
