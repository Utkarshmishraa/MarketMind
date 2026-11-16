'use client';
// T-3418 (owner 12 Nov 2026 22:40): the Kite API list on System › Kite and accounts, owner only (the front door refuses
// the read for a tester or viewer, and this card is then not shown). Every Kite Connect v3 API by area, filtered by
// status with counts: used (where), helpful (not used yet), future (an order, GTT, alert or position change: locked,
// "Future: needs the owner decision (order service)", no switch, no test) and never. A switchable read-only reader has
// an on / off switch (off: market-data does not call it and its screen says switched off) and a Test button that makes
// one read-only call and shows the status, the time taken and a short summary. An API the app needs shows "Always on —
// the app needs it" and no switch (owner 23:20). Each row opens its documentation (owner 23:15): what it does, inputs,
// returned fields, rate limit, how MarketMind uses it and the official page with its retrieved date. Places no order.
import {useState} from 'react';
import {useQueryClient} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {safeHttpUrl} from '@/lib/safe-url';
import {setKiteSwitch, testKiteApi} from '@/hooks/useKiteApi';
import {KITE_API_PATH, filterButtons, filteredGroups, testLine} from './kite-api-model';
import {isoDaysInWords} from '@/lib/ist-format';
import styles from './SystemScreens.module.css';

function RowControls({row, onChanged}) {
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const act = async (work, done) => {
    setBusy(true);
    try { setMsg(done(await work())); await onChanged?.(); } catch (e) { setMsg(e instanceof Error ? e.message : 'Not done'); }
    finally { setBusy(false); }
  };
  return <span className={styles.capControl}>
    {row.switchName ? <button type="button" className={styles.btn} disabled={busy} aria-pressed={row.switchOn}
      data-testid={`kite-api-switch-${row.id}`} title={row.switchChanged || 'On from the settings file'}
      onClick={() => act(() => setKiteSwitch(row.switchName, !row.switchOn), () => (row.switchOn ? 'Switched off' : 'Switched on'))}>
      {row.switchOn ? 'On' : 'Off'}</button> : null}
    {row.canTest ? <button type="button" className={styles.btn} disabled={busy} data-testid={`kite-api-test-${row.id}`}
      onClick={() => act(() => testKiteApi(row.id), testLine)}>Test</button> : null}
    {msg ? <span role="status" className={styles.muted} data-testid={`kite-api-msg-${row.id}`}>{msg}</span> : null}
  </span>;
}

export default function KiteApiCard({body}) {
  const [status, setStatus] = useState('all');
  const client = useQueryClient();
  const refresh = () => client.invalidateQueries({queryKey: ['orchestrator', KITE_API_PATH]});
  const groups = filteredGroups(body, status);
  return <div data-testid="kite-api-list" data-filter={status}>
    <p className={styles.capControl} role="group" aria-label="Show">
      {filterButtons(body).map(b => <button key={b.id} type="button" className={styles.btn} aria-pressed={status === b.id}
        data-testid={`kite-api-filter-${b.id}`} onClick={() => setStatus(b.id)}>{b.label} {b.count}</button>)}
    </p>
    <div className={styles.groups}>
      {groups.map(g => <details key={g.id} className={styles.group} data-testid={`kite-api-group-${g.id}`}>
        <summary>{g.name} <span>{g.rows.length}</span></summary>
        <dl>{g.rows.map(r => <div key={r.id} data-testid={`kite-api-row-${r.id}`} data-status={r.status}>
          <dt>
            <code>{r.title}</code>
            <p className={styles.muted}>{r.returns}{r.rate ? ` · ${r.rate} rate` : ''}</p>
            {r.note ? <p className={styles.muted}>{r.note}</p> : null}
            {r.where ? <p className={styles.muted}>In {r.where}</p> : null}
            {r.switchedWith ? <p className={styles.muted}>{r.switchOn ? 'On' : 'Off'} with its list</p> : null}
            <details data-testid={`kite-api-doc-${r.id}`}>
              <summary className={styles.muted}>Documentation</summary>
              <dl className={styles.rows}>{r.doc.lines.map(([label, value]) => <div key={label} className={styles.row}>
                <dt>{label}</dt><dd className={styles.docValue}>{value}</dd></div>)}</dl>
              {r.doc.url ? <p className={styles.muted}>{safeHttpUrl(r.doc.url) ? <a href={safeHttpUrl(r.doc.url)} target="_blank" rel="noopener noreferrer">{r.doc.url}</a> : r.doc.url} (read {r.doc.retrieved})</p> : null}
            </details>
          </dt>
          <dd><Chip tone={r.tone}>{r.statusWord}</Chip>{r.alwaysOn
            ? <> <Chip tone="ok">{r.alwaysOnLine}</Chip></> : null} <RowControls row={r} onChanged={refresh} /></dd>
        </div>)}</dl>
        <p className={styles.muted}><a href={g.source} target="_blank" rel="noreferrer">Kite docs</a> (read {isoDaysInWords(String(body?.retrieved || ''))})</p>
      </details>)}
    </div>
  </div>;
}
