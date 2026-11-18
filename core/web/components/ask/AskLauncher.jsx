'use client';
// T-2524 (next build 31 Oct: the shell every page loads was 186.5 KB gzip): the shell mounts this launcher, not the Ask
// panel. It draws the same floating button and loads the panel with its model (lib/ask-marketmind.ts and the fact
// formats) on the first press or the first page "Ask about this" (the mm:ask event), then hands over to it with that
// first request, so nothing the owner asked for is lost. A failed download leaves the button; the next press tries again.
import {useCallback, useEffect, useState} from 'react';
import {ASK_EVENT, symbolFromSearch} from '@/lib/ask-open';
import AskButton from './AskButton';

export const loadAskPanel = () => import('./AskMarketMind');

export default function AskLauncher({search = ''}) {
  const [Panel, setPanel] = useState(null);
  const [request, setRequest] = useState(null);   // the first open request: {symbol} (undefined = the page's subject)
  const open = useCallback((symbol) => {
    setRequest({symbol});
    loadAskPanel().then((m) => setPanel(() => m.default)).catch(() => setRequest(null));
  }, []);
  useEffect(() => {
    if (Panel) return undefined;   // the panel listens itself
    const onAsk = (e) => open(e?.detail?.symbol ? String(e.detail.symbol).toUpperCase() : undefined);
    window.addEventListener(ASK_EVENT, onAsk);
    return () => window.removeEventListener(ASK_EVENT, onAsk);
  }, [Panel, open]);
  if (Panel) return <Panel search={search} openWith={request} />;
  return <AskButton subject={symbolFromSearch(search)} expanded={false} onClick={() => open(undefined)} />;
}
