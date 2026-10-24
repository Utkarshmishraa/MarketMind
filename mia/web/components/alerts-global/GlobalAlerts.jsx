'use client';
// T-394.3 / T-1399: mounted once by the app shell (components/shell/Shell.jsx) in the right rail on every page (a safety
// feature). T-1655: the alert rules (alerts-fx.js with desk-format.js), the shell hook and the box (./LiveAlerts.jsx) are
// downloaded right after the first paint instead of with every page's first JavaScript. Until they arrive the rail shows
// the box's empty frame in the same place and size ("checking"), so nothing moves when it fills. Nothing waits longer for
// it: the hook's first read is timed from this mount (startedAt), as it was when the hook mounted here, and a sound needs
// a read first. A failed download is retried every 5 s and says so in the box.
import {useEffect, useRef, useState} from 'react';
import Icon from '../ui/Icon';
import styles from './AlertBox.module.css';
import {createEarlyMessages} from './early-messages';

export const LIVE_RETRY_MS = 5000;
const now = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());

/** The box before its code arrives: the same frame as AlertBox in its "checking" state, with nothing to press. */
function PendingBox({risk, help, failed}) {
  return (
    <aside className={styles.box} aria-label="Alerts" aria-busy="true" data-testid="alert-box-pending" data-state={failed ? 'unreadable' : 'loading'} data-sheet="closed">
      <div className={`${styles.phoneBar} ui-plain`} aria-hidden="true"><b>ALERTS 0</b>{risk?.text ? <span>{risk.text}</span> : null}<span>▴</span></div>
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
  // The framed Desk may say hello before the hook's code arrives: keep its early messages for the hook (./early-messages.js)
  const early = useRef(null);
  if (early.current === null) early.current = createEarlyMessages();
  useEffect(() => {
    const keep = (ev) => early.current.keep(ev);
    window.addEventListener('message', keep);
    return () => window.removeEventListener('message', keep);
  }, []);
  useEffect(() => {
    let on = true, timer = null;
    const load = () => import('./LiveAlerts').then(
      (m) => { if (on) setLive(() => m.default); },
      () => { if (!on) return; setFailed(true); timer = setTimeout(load, LIVE_RETRY_MS); });   // shown in the box, retried
    load();
    return () => { on = false; clearTimeout(timer); };
  }, []);
  const Live = live;
  return Live ? <Live {...props} startedAt={startedAt.current} earlyMessages={early.current} /> : <PendingBox risk={props.risk} help={props.help} failed={failed} />;
}
