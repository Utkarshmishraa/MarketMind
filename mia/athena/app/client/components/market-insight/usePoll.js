'use client';
import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Poll an async loader while the page is visible. A failed refresh keeps the last data and records the error, so a
 * panel can say "stale (refresh failed)" instead of going blank or showing old numbers as live.
 * `key` re-runs the loader immediately (symbol / range changes) and drops the previous key's data, including a reply
 * still in flight for it. `intervalMs` 0 = load once.
 */
export function usePoll(loader, key, intervalMs = 5000) {
  const [state, setState] = useState({ data: null, error: '', loading: true });
  const busy = useRef(false);
  const gen = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  const run = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    const mine = gen.current;
    try {
      const data = await loaderRef.current();
      if (mine === gen.current) setState({ data, error: '', loading: false });
    } catch (error) {
      if (mine === gen.current && error?.name !== 'AbortError') {
        setState(prev => ({ ...prev, error: error?.message || 'Request failed', loading: false }));
      }
    } finally {
      if (mine === gen.current) busy.current = false;
    }
  }, []);

  useEffect(() => {
    gen.current += 1;
    busy.current = false;
    setState({ data: null, error: '', loading: true });
    run();
    if (!intervalMs) return undefined;
    const id = setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState !== 'hidden') run();
    }, intervalMs);
    return () => clearInterval(id);
  }, [key, intervalMs, run]);

  return { ...state, reload: run };
}
