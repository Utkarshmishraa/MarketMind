'use client';

import { useCallback, useEffect, useState } from 'react';
import { getSystemLinks } from '@/lib/api-client';
import PageHeader from './ui/PageHeader';
import IconButton from './ui/IconButton';
import styles from './SystemLinks.module.css';

const TONE = { UP: styles.up, DEGRADED: styles.degraded, DOWN: styles.down, NOT_DEPLOYED: styles.notDeployed };

/** "x/y reachable" counts only services this deployment runs (Docker does not run Project Insight: NOT_DEPLOYED). */
export function reachableSummary(items) {
  const deployed = (items || []).filter(i => i.status !== 'NOT_DEPLOYED');
  return `${deployed.filter(i => i.status === 'UP').length}/${deployed.length} reachable`;
}

// Every part of MarketMind in one place, with a live check from MIA's server.
export default function SystemLinks() {
  const [items, setItems] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try { setItems((await getSystemLinks()).items || []); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'System status unavailable'); }
    finally { setBusy(false); }
  }, []);

  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);

  const groups = [...new Set((items || []).map(i => i.group))];
  return <main className={styles.page} data-system-links>
    <PageHeader title="System" purpose="Which MIA services are reachable. A red or amber row means that service needs attention." meta={items ? reachableSummary(items) : 'Checking…'}
      actions={<IconButton icon="refresh" label="Check again" busy={busy} onClick={load} />} />
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <div className={styles.groups}>
      {groups.map(group => <section key={group} className={styles.group} aria-label={group}>
        <h2>{group}</h2>
        <div className={styles.grid}>
          {items.filter(i => i.group === group).map(i => <a key={i.name} className={styles.card} href={i.url} target="_blank" rel="noopener noreferrer"
            title={`${i.url}${i.http ? ` · HTTP ${i.http}` : ''}${i.ms != null ? ` · ${i.ms} ms` : ''}`}>
            <span className={`${styles.dot} ${TONE[i.status] || styles.down}`} aria-label={i.status} />
            <span className={styles.name}>{i.name} ↗</span>
            <span className={styles.status}>{i.status === 'NOT_DEPLOYED' ? 'NOT DEPLOYED' : i.status}{i.ms != null ? ` · ${i.ms} ms` : ''}</span>
            <span className={styles.desc}>{i.description}</span>
          </a>)}
        </div>
      </section>)}
    </div>
  </main>;
}
