'use client';

// T-192 (T-150 phase 2): data-source selector. Shows the provider serving each data family and lets the user
// switch it explicitly (a confirmation names the effect). State is the Insight data service's (:8004), read and
// written through this app's same-origin `/api/data-sources`; nothing is kept in browser storage.
import {useCallback, useEffect, useState} from 'react';
import {
  SWITCH_WARNING, buildRows, fetchDataSources, providerLabel, selectDataSource,
} from '@/lib/data-sources';
import styles from './DataSourceSelector.module.css';
import {istStamp} from '@/lib/ist-format';

function ProviderBadge({name}) {
  const meta = providerLabel(name);
  return (
    <span className={`${styles.badge} ${styles[meta.tone] || ''}`} title={meta.long}>
      {meta.tone === 'remote' ? 'REMOTE · ' : ''}{meta.short}
    </span>
  );
}

function WarningTip() {
  return (
    <span className={styles.tip} tabIndex={0} role="note" aria-label={SWITCH_WARNING} title={SWITCH_WARNING}>
      ⓘ What switching does
    </span>
  );
}

function SourceRow({row, busy, disabled, onApply}) {
  const [choice, setChoice] = useState(row.current || '');
  useEffect(() => { setChoice(row.current || ''); }, [row.current]);
  const target = row.options.find(o => o.name === choice);
  const blocked = !target || Boolean(target.disabledReason);
  const changed = choice && choice !== row.current;
  return (
    <tr>
      <td>
        <strong>{row.label}</strong>
        <div className={styles.detail}>{row.detail}</div>
      </td>
      <td>
        {row.current ? <ProviderBadge name={row.current} /> : <span className={styles.detail}>Not reported</span>}
        {row.current && !row.isDefault && <div className={styles.detail}>Not the default (Kite)</div>}
        {row.currentHealth && <div className={styles.warn}>Unhealthy: {row.currentHealth}</div>}
      </td>
      <td>
        <div className={styles.control}>
          <select aria-label={`Source for ${row.label}`} value={choice} disabled={disabled || busy}
            onChange={event => setChoice(event.target.value)} title={SWITCH_WARNING}>
            {row.options.map(option => (
              <option key={option.name} value={option.name} disabled={Boolean(option.disabledReason)}>
                {option.label}{option.disabledReason ? ` — unavailable: ${option.disabledReason}` : option.healthNote ? ' — unhealthy' : ''}
              </option>
            ))}
          </select>
          <button type="button" disabled={disabled || busy || !changed || blocked} title={SWITCH_WARNING}
            onClick={() => onApply(row, target)}>
            {busy ? 'Switching…' : 'Switch'}
          </button>
        </div>
        {changed && target?.healthNote && !target.disabledReason && (
          <div className={styles.warn}>{providerLabel(choice).short} is not healthy now: {target.healthNote}</div>
        )}
      </td>
    </tr>
  );
}

export default function DataSourceSelector({compact = false}) {
  const [state, setState] = useState({data: null, error: '', loading: true});
  const [busyType, setBusyType] = useState('');
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try { setState({data: await fetchDataSources(), error: '', loading: false}); }
    catch (error) { setState(previous => ({...previous, error: error?.message || 'Selector unavailable', loading: false})); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const apply = useCallback(async (row, target) => {
    const from = providerLabel(row.current).long, to = providerLabel(target.name).long;
    const health = target.healthNote ? `\n\nWarning: ${to} is not healthy now (${target.healthNote}); ${row.label} will show its error until it recovers.` : '';
    if (!window.confirm(`Switch ${row.label} from ${from} to ${to}?\n\n${SWITCH_WARNING}${health}`)) return;
    setBusyType(row.key); setNotice(null);
    try {
      const result = await selectDataSource(row.key, target.name);
      setNotice({tone: result.warning ? 'warn' : 'ok',
        text: result.warning || `${row.label} now comes from ${to}.`});
    } catch (error) {
      setNotice({tone: 'bad', text: `${row.label} was not switched: ${error?.message || 'request failed'}`});
    } finally {
      setBusyType('');
      load();
    }
  }, [load]);

  const rows = buildRows(state.data);
  const unavailable = Boolean(state.error) && !state.data;

  const table = (
    <table className={styles.table}>
      <thead><tr><th>Data</th><th>Current source</th><th>Choose source <WarningTip /></th></tr></thead>
      <tbody>
        {rows.map(row => (
          <SourceRow key={row.key} row={row} busy={busyType === row.key} disabled={Boolean(busyType) || unavailable}
            onApply={apply} />
        ))}
      </tbody>
    </table>
  );

  const status = (
    <>
      {state.error && <p className={styles.bad} role="alert">
        Data-source selector unavailable: {state.error}. {state.data ? 'Showing the last known selection.' : 'Sources cannot be shown or changed until the MIA Insight data service (:8004) answers.'}
      </p>}
      {notice && <p className={styles[notice.tone]} role="status">{notice.text}</p>}
    </>
  );

  if (compact) {
    return (
      <section className={styles.strip} aria-label="Data sources">
        <span className={styles.stripTitle}>Data sources</span>
        {state.loading && <span className={styles.detail}>Loading…</span>}
        {unavailable && <span className={styles.bad} title={state.error}>Unavailable</span>}
        {rows.filter(r => r.key !== 'instruments').map(row => (
          <span key={row.key} className={styles.stripItem} title={`${row.detail}${row.currentHealth ? ` — unhealthy: ${row.currentHealth}` : ''}`}>
            {row.label} {row.current ? <ProviderBadge name={row.current} /> : '—'}
            {row.currentHealth && <span className={styles.warn}> !</span>}
          </span>
        ))}
        <details className={styles.stripDetails}>
          <summary title={SWITCH_WARNING}>Change</summary>
          {status}
          {table}
        </details>
      </section>
    );
  }

  return (
    <div className={styles.full}>
      <p className={styles.detail}>
        MIA&apos;s Insight data service serves each data family from exactly one provider. Kite (through MIA&apos;s
        Insight data service on :8004) is the default; the remote Insight server (Fyers-backed; only when INSIGHT_REMOTE_BASE_URL is set) can serve
        index quotes, the option chain and candles. Every value MIA shows carries its provider.
      </p>
      {status}
      {state.loading ? <p className={styles.detail}>Loading data sources…</p> : table}
      {state.data?.history?.length > 0 && (
        <details>
          <summary>Recent changes ({state.data.history.length})</summary>
          <ul className={styles.history}>
            {[...state.data.history].reverse().map(item => (
              <li key={`${item.at}-${item.data_type}`}>
                {istStamp(item.at) || 'time unavailable'} · {item.data_type}: {providerLabel(item.from).short} → {providerLabel(item.to).short}
              </li>
            ))}
          </ul>
        </details>
      )}
      <button type="button" onClick={load} disabled={Boolean(busyType)}>Reload sources</button>
    </div>
  );
}
