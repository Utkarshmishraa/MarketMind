'use client';
// T-3285 (owner 9 Nov 2026: the rebuild dropped it): the Console tradebook import, moved back unchanged from
// components/personal/TradebookImport.jsx (deleted in e2cc54be4). Uploads the Zerodha Console tradebook CSV to the server,
// which parses it server-side; the file is not kept in the browser. No order is placed, modified or cancelled.
import {useId, useRef, useState} from 'react';
import {DASH, fmtInt, importTradebook} from '@/lib/personal-trades';
import {accountTitle, showsAccounts} from '@/lib/account-choice';
import styles from './Trades.module.css';

/** T-3854: the account a Console file is filed under when none is picked yet: the main book's, else the first. */
export function defaultImportAccount(choices) {
  const list = Array.isArray(choices) ? choices : [];
  return (list.find(c => c?.role === 'book') || list[0])?.id || '';
}

/** T-4153: the result line's counts, from the server's own answer (`inserted`, `duplicates`, `rejected`). The card read
 *  `imported`, a field the server never sends, so every import said "Imported —". */
export function importCounts(result) {
  const r = result || {};
  return `Imported ${fmtInt(r.inserted ?? DASH)} · duplicates ${fmtInt(r.duplicates ?? DASH)} · rejected ${fmtInt(r.rejected ?? DASH)}`;
}

/** T-3854 (live 17 Nov: every Console file was filed under Account A): with more than one Kite account on this machine
 *  (`choices`, the Trades view's account list) the card asks which account the file belongs to and sends it with the
 *  file; the result names the account it was filed under. One account: no question, as before. */
export default function TradebookImport({onImport = (file, account) => importTradebook(file, undefined, account), onImported, choices = null}) {
  const id = useId();
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const asks = showsAccounts(choices);
  const [picked, setPicked] = useState('');
  const account = asks ? picked || defaultImportAccount(choices) : null;
  const filedUnder = asks ? (choices.find(c => c?.id === (result?.account || account)) || null) : null;

  async function submit(event) {
    event.preventDefault();
    const file = input.current?.files?.[0];
    setBusy(true); setError(''); setResult(null);
    try {
      const data = await onImport(file, account);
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
      {asks ? <label htmlFor={`${id}-account`}>Whose trades are in this file <select id={`${id}-account`} value={account} disabled={busy}
        data-testid="import-account" onChange={e => setPicked(e.target.value)}>
        {choices.map(c => <option key={c.id} value={c.id}>{accountTitle(c)}</option>)}</select></label> : null}
      <button type="submit" className={styles.pill} disabled={busy}>{busy ? 'Importing…' : 'Import'}</button>
    </form>
    {error ? <p className="ui-state" data-tone="act" role="alert">{error}</p> : null}
    {result ? <div role="status">
      {importCounts(result)}
      {filedUnder ? <span data-testid="import-filed-under"> · filed under {accountTitle(filedUnder)}</span> : null}
      <span className={styles.dim}> · source: MarketMind server tradebook import</span>
      {errors.length ? <ul>{errors.slice(0, 20).map((e, i) => <li key={i}>{typeof e === 'string' ? e : (e?.message || JSON.stringify(e))}</li>)}</ul> : null}
    </div> : null}
    <p className={styles.dim}>Kite gives only today&apos;s orders and fills; older history comes from the Console tradebook import.</p>
  </div>;
}
