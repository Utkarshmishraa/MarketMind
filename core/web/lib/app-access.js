// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
import {useEffect, useState} from 'react';
import {isLoopbackHostname, isTrustedAppHostname} from './backend-transport';

export const onThisPc = location => Boolean(location) && isLoopbackHostname(location.hostname);
export const isTrustedAppLocation = location => Boolean(location) && isTrustedAppHostname(location.hostname);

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
