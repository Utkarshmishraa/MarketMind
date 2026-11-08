'use client';
// The main chart's live price and forming candle from the one Kite price stream (moved from the old LiveChart). The
// status word: CONNECTING, WAITING FOR TICK, LIVE, STALE TICK, DISCONNECTED. Day and week candles take no live bar.
import {useEffect, useState} from 'react';
import {subscribeLivePricesStream} from '@/lib/api-client';
import {liveIntervalSeconds, nextLiveCandle} from './live-candle';

export function useLiveTick({symbol, exchange, timeframe, staleSeconds, historyRef, enabled = true}) {
  const [tick, setTick] = useState(null);
  const [candle, setCandle] = useState(null);
  const [status, setStatus] = useState('CONNECTING');
  useEffect(() => {
    setTick(null);
    setCandle(null);
    setStatus('CONNECTING');
    if (!symbol || !enabled) return undefined;
    let active = true;
    const market = exchange || 'NSE';
    const subscription = subscribeLivePricesStream(packet => {
      if (!active) return;
      if (packet?.ws?.connected === false || packet?.error) {
        setStatus('DISCONNECTED');
        setTick(previous => (previous ? {...previous, connected: false} : null));
        return;
      }
      if (packet?.ws?.connected === true) setStatus(previous => (previous === 'LIVE' ? previous : 'WAITING FOR TICK'));
      const row = (packet?.prices || []).find(price => String(price?.symbol || '').toUpperCase() === String(symbol).toUpperCase()
        && String(price?.exchange || '').toUpperCase() === market);
      const ltp = Number(row?.ltp);
      if (!row || !Number.isFinite(ltp) || ltp <= 0) return;
      const sourceAge = Number(row.ageSeconds);
      if (Number.isFinite(sourceAge) && sourceAge > (staleSeconds || 120)) { setStatus('STALE TICK'); return; }
      const received = Math.floor(Date.now() / 1000 - (Number.isFinite(sourceAge) ? sourceAge : 0));
      const at = Math.floor(Date.parse(row.priceAt || row.receivedAt || '') / 1000) || received;
      const next = {ltp, at, received, connected: true, symbol, exchange: market};
      setStatus('LIVE');
      setTick(next);
      const interval = liveIntervalSeconds(timeframe);
      if (interval) setCandle(previous => nextLiveCandle(previous, next, interval, historyRef.current));
    }, [`${market}:${symbol}`]);
    return () => { active = false; subscription.close(); };
  }, [symbol, exchange, timeframe, staleSeconds, historyRef, enabled]);
  return {tick, candle, status};
}
