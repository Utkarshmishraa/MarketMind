'use client';
// T-394.3 / T-1399: mounted once by the app shell (components/shell/Shell.jsx) in the right rail on every page (a safety
// feature). T-1655: the alert rules (alerts-fx.js with desk-format.js), the shell hook and the box (./LiveAlerts.jsx) are
// downloaded right after the first paint instead of with every page's first JavaScript. Until they arrive the rail shows
// the box's empty frame in the same place and size ("checking"), so nothing moves when it fills. A failed download is
// retried every 5 s and says so in the box.
// T-1999 / T-2477 (live 31 Oct: every page's settled time ended at this download, ~1.1 s after the load, then the alerts read at
// 1.5 s and its acks read after it, while the page's own reads had finished at 0.3 s; the timing rule counts every read
// and chunk that starts within settleQuietMs of the last one): the download and the first alerts read start when the rail
// mounts, beside the page's first reads, instead of after the load event, an idle moment and a 1 s cap (T-1724). The
// code still is not part of any page's first JavaScript (T-1655); the frame below holds the box's place until it arrives.
import {useEffect, useState} from 'react';
import Icon from '../ui/Icon';
import styles from './AlertBox.module.css';

export const LIVE_RETRY_MS = 5000;

/** The box before its code arrives: the same frame as AlertBox in its "checking" state, with nothing to press. */
function PendingBox({failed}) {
  return (
    <aside id="shell-alerts" tabIndex={-1} className={styles.box} aria-label="Alerts" aria-busy="true" data-testid="alert-box-pending" data-state={failed ? 'unreadable' : 'loading'}>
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
      </div>
    </aside>
  );
}

export default function GlobalAlerts(props) {
  const [live, setLive] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let on = true, timer = null;
    const load = () => import('./LiveAlerts').then(
      (m) => { if (on) setLive(() => m.default); },
      () => { if (!on) return; setFailed(true); timer = setTimeout(load, LIVE_RETRY_MS); });   // shown in the box, retried
    load();
    return () => { on = false; clearTimeout(timer); };
  }, []);
  const Live = live;
  return Live ? <Live {...props} /> : <PendingBox failed={failed} />;
}
