import {useEffect, useState} from 'react';
import {isLoopbackHostname, isTrustedAppHostname} from './backend-transport';
import {aiadKnowledgeUrl} from './aiad';

export const onThisPc = location => Boolean(location) && isLoopbackHostname(location.hostname);
export const isTrustedAppLocation = location => Boolean(location) && isTrustedAppHostname(location.hostname);

/** AIAD is a separate local service and is not routed through the Tailscale Serve client entry point. */
export function aiadLinkFor(location, symbol = '') {
  return onThisPc(location) ? aiadKnowledgeUrl(symbol) : null;
}

export function useOnThisPc() {
  const [local, setLocal] = useState(null);
  useEffect(() => setLocal(onThisPc(window.location)), []);
  return local;
}

export function useTrustedAppAccess() {
  const [trusted, setTrusted] = useState(false);
  useEffect(() => setTrusted(isTrustedAppLocation(window.location)), []);
  return trusted;
}
