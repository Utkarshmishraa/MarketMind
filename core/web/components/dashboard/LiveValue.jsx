'use client';
import {useEffect, useRef, useState} from 'react';

/** Return the direction for a changed numeric cell when its one-second flash budget allows it. */
export function nextTick(previous, current, now, lastFlashAt) {
  const numeric = value => (typeof value === 'number' || (typeof value === 'string' && value.trim() !== '')) && Number.isFinite(Number(value));
  if (!numeric(previous) || !numeric(current) || Number(previous) === Number(current)) return null;
  if (lastFlashAt !== null && now - lastFlashAt < 1000) return null;
  return {direction: Number(current) > Number(previous) ? 'up' : 'down', at: now};
}

/** A cell-only, throttled change cue. Its parent keeps the stable day-direction colour. */
export default function LiveValue({value, children, className, direction, as: Tag = 'span', ...attributes}) {
  const previous = useRef(value);
  const lastFlashAt = useRef(null);
  const timer = useRef(null);
  const [tick, setTick] = useState('');
  useEffect(() => {
    const change = nextTick(previous.current, value, Date.now(), lastFlashAt.current);
    previous.current = value;
    if (!change) return;
    lastFlashAt.current = change.at;
    setTick(change.direction);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setTick(''), 400);
  }, [value]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return <Tag className={className} data-dir={direction} data-tick={tick || undefined} {...attributes}>{children}</Tag>;
}
