// T-398 (P5 / review): a poll that makes ZERO requests while the tab is hidden and refetches once when it becomes
// visible again. `doc` and the timer functions are injectable for tests.
export function createVisibilityPoller({ load, intervalMs, doc = globalThis.document, setTimer = globalThis.setInterval, clearTimer = globalThis.clearInterval } = {}) {
  let timer = null, stopped = false;
  const hidden = () => Boolean(doc?.hidden);
  const tick = () => { if (!stopped && !hidden()) load(); };
  const arm = () => { if (timer === null && !stopped) timer = setTimer(tick, intervalMs); };
  const disarm = () => { if (timer !== null) { clearTimer(timer); timer = null; } };
  const onVisibility = () => {
    if (hidden()) { disarm(); return; }
    load();
    disarm(); arm();
  };
  if (!hidden()) { load(); arm(); }
  doc?.addEventListener?.('visibilitychange', onVisibility);
  return () => { stopped = true; disarm(); doc?.removeEventListener?.('visibilitychange', onVisibility); };
}
