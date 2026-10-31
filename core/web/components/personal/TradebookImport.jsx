'use client';

import { useId, useRef, useState } from 'react';
import { DASH, fmtInt } from '@/lib/personal-trades';
import styles from './TradeParts.module.css';

// Uploads the Zerodha Console tradebook CSV to the server, which parses it server-side. The file is not kept in the browser.
// T-1227: the upload is the page hook's action (usePersonalActions.importTradebook, passed in as onImport).
export default function TradebookImport({ onImport, onImported }) {
  const id = useId();
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    const file = input.current?.files?.[0];
    setBusy(true); setError(''); setResult(null);
    try {
      if (!onImport) throw new Error('Import failed');
      const data = await onImport(file);
      setResult(data);
      if (input.current) input.current.value = '';
      onImported?.();
    } catch (e) { setError(e instanceof Error ? e.message : 'Import failed'); }
    finally { setBusy(false); }
  }

  const errors = Array.isArray(result?.errors) ? result.errors : [];
  return <form className={styles.import} onSubmit={submit} aria-label="Import Zerodha Console tradebook">
    <label className={styles.field} htmlFor={id}>Console tradebook CSV
      <input id={id} ref={input} type="file" accept=".csv,text/csv" disabled={busy} />
    </label>
    <button type="submit" className={styles.button} disabled={busy}>{busy ? 'Importing…' : 'Import'}</button>
    {error ? <p className={styles.error} role="alert">{error}</p> : null}
    {result ? <div className={styles.result} role="status">
      Imported {fmtInt(result.imported ?? DASH)} · duplicates {fmtInt(result.duplicates ?? DASH)} · rejected {fmtInt(result.rejected ?? DASH)}
      <span className={styles.source}> · source: MarketMind server tradebook import</span>
      {errors.length ? <ul>{errors.slice(0, 20).map((e, i) => <li key={i}>{typeof e === 'string' ? e : (e?.message || JSON.stringify(e))}</li>)}</ul> : null}
    </div> : null}
  </form>;
}
