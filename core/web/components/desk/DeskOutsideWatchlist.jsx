'use client';
// T-2435 (owner 30 Oct 2026): "Your watchlist (outside calls)" on the Desk. Search a contract (the Liquide / Telegram apps
// block copying, so the search form is the main way in), give the optional entry / stop / targets / lot, Check (MarketMind's
// rule checks on one live quote) and Save as Watching or Bought; pasting the call text stays as a second way. The cards
// show the live price, the distance to each level, the checks again on that price and, for a bought call, your Kite
// position. OUTSIDE CALL: never a MarketMind idea, never Ready to take, never an order. Words come from the server.
import {useEffect, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {sessionPeriod} from '@/lib/poll-cadence';
import {checkCall, checkView, DEFAULT_OUTSIDE_SOURCE, fetchWatchlist, markCall, saveCall, searchContracts} from '../paper-ledger/outside-calls';
import OutsideSourceField from '../paper-ledger/OutsideSourceField';
import {WATCHLIST_LABEL, actionConfirmed, contractOptions, watchlistView} from './outside-watchlist-model';
import s from './DeskOutsideWatchlist.module.css';

const EMPTY = {q: '', contract: null, entryKind: 'ABOVE', entry: '', entryLow: '', entryHigh: '', stop: '', targets: '', lot: '',
  source: DEFAULT_OUTSIDE_SOURCE, state: 'WATCHING', text: '', paste: false};

function Verdict({view}) {
  if (!view) return null;
  return <div className={s.verdict} data-tone={view.tone} data-testid="outside-verdict">
    <strong>{view.headline}</strong>
    <span className={s.muted}>{view.label}</span>
    <ul>{view.lines.map(l => <li key={l.check} data-mark={l.mark}>{l.check}: {l.text}</li>)}</ul>
  </div>;
}

export function AddCallForm({fetcher = fetch, onSaved}) {
  const [form, setForm] = useState(EMPTY);
  const [hits, setHits] = useState([]);
  const [searchNote, setSearchNote] = useState('');
  const [checked, setChecked] = useState(null);
  const [said, setSaid] = useState('');
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);
  const {q, paste, ...callForm} = form;
  const body = paste ? {text: form.text, source: form.source, state: form.state} : {...callForm};
  const key = JSON.stringify(body);
  const check = checked && checked.key === key ? checked.view : null;
  const set = (field, value) => { setForm(f => ({...f, [field]: value})); setSaid(''); };
  const edit = field => e => set(field, e.target.value);

  useEffect(() => {
    clearTimeout(timer.current);
    if (paste || !q.trim()) { setHits([]); setSearchNote(''); return undefined; }
    timer.current = setTimeout(async () => {
      try {
        const out = await searchContracts(fetcher, q);
        setHits(contractOptions(out.items));
        setSearchNote(out.items?.length ? '' : 'No contract matches: try "NIFTY 22750 CE"');
      } catch (error) { setHits([]); setSearchNote(`Search unavailable: ${error.message}`); }
    }, 250);
    return () => clearTimeout(timer.current);
  }, [q, paste, fetcher]);

  const pick = option => { if (option) set('contract', option.item); };
  const ready = paste ? Boolean(form.text.trim()) : Boolean(form.contract);

  async function onCheck() {
    setBusy(true); setSaid('');
    try { setChecked({key, view: checkView(await checkCall(fetcher, body))}); }
    catch (error) { setChecked({key, view: {ok: false, lines: [`Could not check: ${error.message}`]}}); }
    finally { setBusy(false); }
  }
  async function onSave() {
    setBusy(true);
    try {
      const saved = await saveCall(fetcher, body);
      setSaid(`Added to your watchlist as ${saved.call.state === 'BOUGHT' ? 'Bought' : 'Watching'}: ${saved.call.summary}`);
      setForm(f => ({...EMPTY, source: f.source})); setChecked(null); setHits([]);
      onSaved?.();
    } catch (error) { setSaid(`Not added: ${error.message}`); }
    finally { setBusy(false); }
  }
  const submit = e => { e.preventDefault(); if (busy || !ready) return; if (check?.ok) onSave(); else onCheck(); };

  return <form className={s.form} onSubmit={submit} data-testid="outside-add-form" aria-label="Add an outside call">
    <div className={s.row}>
      <button type="button" className={s.link} onClick={() => set('paste', !paste)} aria-pressed={paste}>
        {paste ? 'Search a contract instead' : 'Paste the call text instead'}</button>
    </div>
    {paste ? <label className={s.field}>The call text
      <textarea rows={2} value={form.text} onChange={edit('text')} data-testid="outside-paste" placeholder="NIFTY 3 NOV 22750 CE above 219, target 250/270/300, SL 180" />
    </label> : <>
      <label className={s.field}>Contract
        <input type="search" value={q} onChange={edit('q')} placeholder="NIFTY 22750 CE" autoComplete="off" data-testid="outside-search"
          onKeyDown={e => { if (e.key === 'Enter' && !form.contract && hits.length) { e.preventDefault(); pick(hits[0]); } }} />
      </label>
      {hits.length ? <label className={s.field}>Pick the contract and expiry
        <select size={Math.min(6, hits.length)} value={form.contract ? String(form.contract.instrument_token) : ''} data-testid="outside-pick"
          onChange={e => pick(hits.find(h => h.value === e.target.value))}>
          {hits.map(h => <option key={h.value} value={h.value}>{h.label}</option>)}
        </select></label> : null}
      {searchNote ? <p className={s.muted} role="status">{searchNote}</p> : null}
      {form.contract ? <p className={s.picked} data-testid="outside-picked">{form.contract.label}</p> : null}
      <div className={s.row}>
        <label className={s.field}>Entry
          <select value={form.entryKind} onChange={edit('entryKind')} data-testid="outside-entry-kind">
            <option value="ABOVE">above</option><option value="BELOW">below</option><option value="RANGE">range</option>
          </select></label>
        {form.entryKind === 'RANGE' ? <>
          <label className={s.field}>Low<input inputMode="decimal" value={form.entryLow} onChange={edit('entryLow')} data-testid="outside-entry-low" /></label>
          <label className={s.field}>High<input inputMode="decimal" value={form.entryHigh} onChange={edit('entryHigh')} data-testid="outside-entry-high" /></label>
        </> : <label className={s.field}>Price<input inputMode="decimal" value={form.entry} onChange={edit('entry')} placeholder="optional" data-testid="outside-entry" /></label>}
        <label className={s.field}>Stop<input inputMode="decimal" value={form.stop} onChange={edit('stop')} placeholder="optional" data-testid="outside-stop" /></label>
        <label className={s.field}>Targets<input value={form.targets} onChange={edit('targets')} placeholder="250/270/300" data-testid="outside-targets" /></label>
        <label className={s.field}>Lot size<input inputMode="numeric" value={form.lot} onChange={edit('lot')} placeholder={form.contract?.lot_size ? String(form.contract.lot_size) : 'from Kite'} data-testid="outside-lot" /></label>
      </div>
    </>}
    <div className={s.row}>
      <OutsideSourceField className={s.field} value={form.source} onChange={edit('source')} testId="outside-source" />
      <label className={s.field}>Add as
        <select value={form.state} onChange={edit('state')} data-testid="outside-state">
          <option value="WATCHING">Watching</option><option value="BOUGHT">Bought</option>
        </select></label>
      <button type="button" onClick={onCheck} disabled={busy || !ready} data-testid="outside-check">Check</button>
      <button type="submit" disabled={busy || !check?.ok} data-testid="outside-save" title={check?.ok ? 'Save exactly what is shown' : 'Check first'}>Save</button>
    </div>
    {check ? <div className={s.checked} role="status" data-ok={check.ok ? 'yes' : 'no'} data-testid="outside-checked">
      {check.lines.map(line => <p key={line}>{line}</p>)}
      <Verdict view={check.verdict} />
    </div> : null}
    {said ? <p role="status" data-testid="outside-said">{said}</p> : null}
  </form>;
}

export default function DeskOutsideWatchlist({fetcher = fetch}) {
  const q = useQuery({queryKey: QUERY_KEYS.outsideWatchlist(), queryFn: () => fetchWatchlist(fetcher),
    refetchInterval: () => sessionPeriod(15000), refetchIntervalInBackground: false, retry: false});
  const [adding, setAdding] = useState(false);
  const [said, setSaid] = useState('');
  const view = watchlistView(q.data);
  async function onMark(id, action) {
    // T-2425: Withdraw asks once (the browser's confirm); nothing is sent when the trader says no
    if (!actionConfirmed(action, q => typeof window !== 'undefined' && window.confirm(q))) return;
    const {mark} = action;
    try { await markCall(fetcher, id, mark); setSaid(''); q.refetch(); }
    catch (error) { setSaid(`Not changed: ${error.message}`); }
  }
  return <section className={s.wrap} data-testid="desk-outside-watchlist" aria-labelledby="desk-outside-watchlist-h">
    <header className={s.head}>
      <h2 id="desk-outside-watchlist-h">Your watchlist (outside calls)</h2>
      <button type="button" onClick={() => setAdding(a => !a)} aria-expanded={adding} data-testid="outside-add">{adding ? 'Close' : 'Add a call'}</button>
    </header>
    <p className={s.label}><strong>{WATCHLIST_LABEL}</strong></p>
    {adding ? <AddCallForm fetcher={fetcher} onSaved={() => q.refetch()} /> : null}
    {q.error ? <p className={s.muted} role="status">Your watchlist is unavailable: {q.error.message}</p> : null}
    {view ? <>
      <p className={s.muted}>{view.session}</p>
      {view.capNote ? <p className={s.muted}>{view.capNote}</p> : null}
      {view.cards.length ? <ul className={s.cards}>{view.cards.map(c => <li key={c.id} data-tone={c.tone} data-testid="outside-card">
        <strong>{c.title}</strong>
        <span className={s.muted}>{c.state} · from {c.source}{c.called ? ` · added ${c.called}` : ''}</span>
        {c.lines.map(([k, v]) => <span key={k}>{k}: {v}</span>)}
        <Verdict view={c.verdict} />
        <div className={s.row}>{c.actions.map(a => <button key={a.mark} type="button" onClick={() => onMark(c.id, a)} data-testid={`outside-mark-${a.mark}`}>{a.label}</button>)}</div>
      </li>)}</ul> : <p className={s.muted}>Nothing on your watchlist. Add a call you got from Liquide or Telegram.</p>}
    </> : null}
    {said ? <p role="status">{said}</p> : null}
  </section>;
}
