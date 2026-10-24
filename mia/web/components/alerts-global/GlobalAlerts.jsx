'use client';
// T-394.3 / T-1399: mounted once by the app shell (components/shell/Shell.jsx) in the right rail on every page (a safety
// feature). T-1655: the alert rules (alerts-fx.js with desk-format.js), the shell hook and the box (./LiveAlerts.jsx) are
// downloaded right after the first paint instead of with every page's first JavaScript. Until they arrive the rail shows
// the box's empty frame in the same place and size ("checking"), so nothing moves when it fills. Nothing waits longer for
// it: the hook's first read is timed from this mount (startedAt), as it was when the hook mounted here, and a sound needs
// a read first. A failed download is retried every 5 s and says so in the box.
// T-1724: the download starts once the page has settled (its load event, then an idle moment), so the page's own code and
// first reads go first; at the latest SETTLE_MAX_MS after the mount, so the code is there before the first alert read
// (1.5 s after the mount, useGlobalAlerts FIRST_READ_MS). The rules no longer bring the whole Desk formatting file
// (alerts-fx.js reads the small fmt-core.js).
import {useEffect, useRef, useState} from 'react';
import Icon from '../ui/Icon';
import styles from './AlertBox.module.css';

export const LIVE_RETRY_MS = 5000;
export const SETTLE_MAX_MS = 1000;
const now = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());

/** The box before its code arrives: the same frame as AlertBox in its "checking" state, with nothing to press. */
function PendingBox({risk, help, failed}) {
  return (
    <aside id="shell-alerts" tabIndex={-1} className={styles.box} aria-label="Alerts" aria-busy="true" data-testid="alert-box-pending" data-state={failed ? 'unreadable' : 'loading'} data-sheet="closed">
      <div className={`${styles.phoneBar} ui-plain`} aria-hidden="true" data-urgency="info"><b>ALERTS 0</b>{risk?.text ? <span>{risk.text}</span> : null}<span>▴</span></div>
      <div className={styles.head}>
        <strong>ALERTS</strong>
        <span className={styles.count} data-zero="true" aria-hidden="true">0</span>
        <span className={styles.need}>{failed ? 'not loaded' : 'checking'}</span>
        <span className={styles.sound} aria-hidden="true"><Icon name="sound" size={13} /></span>
      </div>
      <ol className={styles.list}>{failed ? <li className={styles.empty}>Alerts not loaded yet: retrying.</li> : null}</ol>
      <div className={styles.folds} aria-hidden="true">
        <button type="button" className="ui-plain" tabIndex={-1}>▸ Seen today (0)</button>
        <button type="button" className="ui-plain" tabIndex={-1}>▸ Information (0)</button>
      </div>
      <div className={styles.foot}>
        <p className={styles.checked}>Not checked yet</p>
        {help ? help(`${styles.help} ui-plain`) : null}
      </div>
    </aside>
  );
}

export default function GlobalAlerts(props) {
  const startedAt = useRef(null);
  if (startedAt.current === null) startedAt.current = now();
  const [live, setLive] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let on = true, started = false, timer = null, idle = null;
    const load = () => import('./LiveAlerts').then(
      (m) => { if (on) setLive(() => m.default); },
      () => { if (!on) return; setFailed(true); timer = setTimeout(load, LIVE_RETRY_MS); });   // shown in the box, retried
    const start = () => { if (on && !started) { started = true; clearTimeout(cap); load(); } };
    const cap = setTimeout(start, SETTLE_MAX_MS);
    const whenIdle = () => { idle = typeof requestIdleCallback === 'function' ? requestIdleCallback(start, {timeout: SETTLE_MAX_MS}) : setTimeout(start, 0); };
    if (document.readyState === 'complete') whenIdle(); else window.addEventListener('load', whenIdle, {once: true});
    return () => {
      on = false; clearTimeout(timer); clearTimeout(cap); window.removeEventListener('load', whenIdle);
      if (idle !== null) { if (typeof cancelIdleCallback === 'function') cancelIdleCallback(idle); clearTimeout(idle); }
    };
  }, []);
  const Live = live;
  return Live ? <Live {...props} startedAt={startedAt.current} /> : <PendingBox risk={props.risk} help={props.help} failed={failed} />;
}
