// T-394.3: the one-line CRITICAL banner shown on every Athena page (design §5). Presentational only (unit-tested):
// "contract · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision", "Show on the desk" and "Acknowledge"
// (= seen; not rendered on a read-only session). Nothing here approves, orders or changes a trade.
import Link from 'next/link';
import styles from './CriticalBanner.module.css';
import {bannerLine, canAcknowledge} from './model';

export default function CriticalBanner({items = [], readOnly, onAck = () => {}, showDeskLink = true, soundBlocked = false,
  onEnableSound = () => {}, announce = ''}) {
  const top = items[0] || null;
  return (
    <>
      {/* The live region changes only when a NEW critical alert arrives (never on a route change). */}
      <div className={styles.sr} data-testid="global-alert-announcer" role="alert" aria-live="assertive">{announce}</div>
      {top ? (
        <aside className={styles.banner} data-global-alert={top.event} data-sev={top.severity} aria-label="Critical alert on a held trade">
          <strong className={styles.label}>{top.severity === 'critical' ? 'URGENT' : 'STOP NEAR'}</strong>
          <span className={styles.text} data-testid="global-alert-visible-text" aria-hidden="true" title={top.ageTitle || top.text}>{bannerLine(top)}</span>
          {items.length > 1 ? <span className={styles.more}>+{items.length - 1} more</span> : null}
          {soundBlocked ? (
            <button type="button" className={styles.btn} onClick={onEnableSound} title="Browsers need one click before a page may play sound">
              Enable sound</button>
          ) : null}
          {showDeskLink ? <Link className={styles.btn} href="/orchestrator">Show on the desk</Link> : null}
          {canAcknowledge(readOnly) ? (
            <button type="button" className={`${styles.btn} ${styles.ack}`} onClick={() => onAck(top)}
              title="Acknowledge = seen: stops this alert's banner and sound (the alert stays in the desk's feed)">Acknowledge</button>
          ) : readOnly === true ? <span className={styles.note}>read-only: acknowledge on the PC</span> : null}
        </aside>
      ) : null}
    </>
  );
}
