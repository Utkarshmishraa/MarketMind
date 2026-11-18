import {useEffect, useState} from 'react';
import {isLoopbackHostname, isTrustedAppHostname} from './backend-transport';

type Where = {hostname: string} | null | undefined;
export const onThisPc = (location: Where): boolean => !!location && isLoopbackHostname(location.hostname);
export const isTrustedAppLocation = (location: Where): boolean => !!location && isTrustedAppHostname(location.hostname);

export function useOnThisPc(): boolean | null {
  const [local, setLocal] = useState<boolean | null>(null);
  useEffect(() => setLocal(onThisPc(window.location)), []);
  return local;
}

export function useTrustedAppAccess(): boolean {
  const [trusted, setTrusted] = useState(false);
  useEffect(() => setTrusted(isTrustedAppLocation(window.location)), []);
  return trusted;
}
