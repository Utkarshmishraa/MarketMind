'use client';
import { useEffect, useRef, useState } from 'react';
import s from './MarketInsightV2.module.css';

/** Return the one-cell flash direction; changing symbols and the first value never flash. */
export function tickFlash(previous, next, lastFlashAt, now, sameCell = true) {
  if (!sameCell || Object.is(previous, next) || now - lastFlashAt < 1000) return null;
  if (typeof previous === 'number' && typeof next === 'number' && Number.isFinite(previous) && Number.isFinite(next)) {
    return next > previous ? 'up' : next < previous ? 'down' : null;
  }
  return 'change';
}

export default function TickValue({ identity, value, children }) {
  const previous = useRef(null);
  const timer = useRef(null);
  const [flash, setFlash] = useState('');

  useEffect(() => {
    const old = previous.current;
    const now = Date.now();
    const nextFlash = old ? tickFlash(old.value, value, old.lastFlashAt, now, old.identity === identity) : null;
    previous.current = { identity, value, lastFlashAt: nextFlash ? now : old?.lastFlashAt || 0 };
    if (timer.current) clearTimeout(timer.current);
    if (!nextFlash) { setFlash(''); return undefined; }
    setFlash(nextFlash);
    timer.current = setTimeout(() => setFlash(''), 400);
    return undefined;
  }, [identity, value]);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  return <span className={flash ? s[`tick${flash[0].toUpperCase()}${flash.slice(1)}`] : undefined}
    data-tick-flash={flash || undefined}>{children}</span>;
}
