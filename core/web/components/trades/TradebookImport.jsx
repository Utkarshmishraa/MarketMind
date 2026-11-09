'use client';
// T-3285 (owner 9 Nov 2026: the rebuild dropped it): the Console tradebook import, moved back unchanged from
// components/personal/TradebookImport.jsx (deleted in e2cc54be4). Uploads the Zerodha Console tradebook CSV to the server,
// which parses it server-side; the file is not kept in the browser. No order is placed, modified or cancelled.
import {useId, useRef, useState} from 'react';
import {DASH, fmtInt, importTradebook} from '@/lib/personal-trades';
import styles from './Trades.module.css';

export default function TradebookImport({onImport = importTradebook, onImported}) {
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
      const data = await onImport(file);
      setResult(data);
      if (input.current) input.current.value = '';
      onImported?.();
    } catch (e) { setError(e instanceof Error ? e.message : 'Import failed'); }
    finally { setBusy(false); }
  }

  const errors = Array.isArray(result?.errors) ? result.errors : [];
  return <div data-testid="tradebook-import">
    <form className={styles.noteForm} onSubmit={submit} aria-label="Import Zerodha Console tradebook">
      <label htmlFor={id}>Console tradebook file (.csv) <input id={id} ref={input} type="file" accept=".csv,text/csv" disabled={busy} /></label>
      <button type="submit" className={styles.pill} disabled={busy}>{busy ? 'Importing…' : 'Import'}</button>
    </form>
    {error ? <p className="ui-state" data-tone="act" role="alert">{error}</p> : null}
    {result ? <div role="status">
      Imported {fmtInt(result.imported ?? DASH)} · duplicates {fmtInt(result.duplicates ?? DASH)} · rejected {fmtInt(result.rejected ?? DASH)}
      <span className={styles.dim}> · source: MarketMind server tradebook import</span>
      {errors.length ? <ul>{errors.slice(0, 20).map((e, i) => <li key={i}>{typeof e === 'string' ? e : (e?.message || JSON.stringify(e))}</li>)}</ul> : null}
    </div> : null}
    <p className={styles.dim}>Kite gives only today&apos;s orders and fills; older history comes from the Console tradebook import.</p>
  </div>;
}
