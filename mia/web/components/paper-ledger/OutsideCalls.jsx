'use client';
// T-2218 outside benchmark (Backtest › Paper): paste a third-party option call, check what it parses to, save it as an
// OUTSIDE CALL, and see it next to MarketMind's own paper ideas. Followed on paper after each close; never an order.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {OUTSIDE_LABEL, checkCall, checkView, compareView, fetchOutsideCalls, saveCall} from './outside-calls';
import s from './PaperLedger.module.css';

export default function OutsideCalls() {
  const [weeks, setWeeks] = useState(4);
  const [months, setMonths] = useState(0);        // T-2433: 0 = the weeks view, else calendar months compared per month
  const [form, setForm] = useState({text: '', source: '', time: ''});
  const [checked, setChecked] = useState(null);     // {key, view} of the last check
  const [said, setSaid] = useState('');
  const [busy, setBusy] = useState(false);
  const q = useQuery({queryKey: QUERY_KEYS.outsideCalls(weeks, months), queryFn: () => fetchOutsideCalls(fetch, weeks, months),
    staleTime: 60_000, retry: false, refetchOnWindowFocus: false});
  const view = compareView(q.data);
  const key = JSON.stringify(form);
  const check = checked && checked.key === key ? checked.view : null;
  const edit = field => event => { setForm(state => ({...state, [field]: event.target.value})); setSaid(''); };

  async function onCheck() {
    setBusy(true); setSaid('');
    try { setChecked({key, view: checkView(await checkCall(fetch, form))}); }
    catch (error) { setChecked({key, view: {ok: false, lines: [`Could not check: ${error.message}`]}}); }
    finally { setBusy(false); }
  }

  async function onSave() {
    setBusy(true);
    try {
      const saved = await saveCall(fetch, form);
      setSaid(`Saved as an outside call: ${saved.call.summary}. It is followed on paper after today's close.`);
      setForm(state => ({...state, text: ''})); setChecked(null);
      q.refetch();
    } catch (error) { setSaid(`Not saved: ${error.message}`); }
    finally { setBusy(false); }
  }

  return <section className={s.session} aria-labelledby="outside-calls-heading" data-testid="outside-calls">
    <h2 id="outside-calls-heading">Outside calls</h2>
    <p className={s.banner}><strong>{OUTSIDE_LABEL}</strong>
      <span>Calls you paste from a channel, followed on paper with MarketMind's fill and cost rules. Not a MarketMind idea and not a recommendation; never counted in MarketMind's scores. No order is ever placed.</span></p>
    <div className={s.toolbar}>
      <label className={`${s.sessionPicker} ${s.paste}`}>Paste one call
        <textarea className={s.select} rows={3} value={form.text} onChange={edit('text')} data-testid="outside-call-text"
          placeholder="NIFTY 3 NOV 22750 CE above 219, target 250/270/300, SL 180, lot 65" />
      </label>
      <label className={s.sessionPicker}>From
        <input className={s.select} type="text" value={form.source} onChange={edit('source')} placeholder="Liquide (default), Telegram…" maxLength={80} />
      </label>
      <label className={s.sessionPicker}>Called at (IST)
        <input className={s.select} type="text" inputMode="numeric" value={form.time} onChange={edit('time')} placeholder="now, or 10:40" maxLength={5} />
      </label>
      <button className={s.button} type="button" onClick={onCheck} disabled={busy || !form.text.trim()} data-testid="outside-call-check">Check</button>
      <button className={s.button} type="button" onClick={onSave} disabled={busy || !check?.ok} data-testid="outside-call-save"
        title={check?.ok ? 'Save exactly what is shown' : 'Check the call first'}>Save as outside call</button>
    </div>
    {check ? <div className={`${s.state}${check.ok ? '' : ` ${s.error}`}`} role="status" data-testid="outside-call-checked" data-ok={check.ok ? 'yes' : 'no'}>
      {check.lines.map(line => <p key={line}>{line}</p>)}
    </div> : null}
    {said ? <p className={s.state} role="status">{said}</p> : null}

    <div className={s.mode} role="group" aria-label="Comparison span">
      {[1, 4, 12].map(w => <button key={w} className={s.button} type="button" aria-pressed={!months && weeks === w} onClick={() => { setMonths(0); setWeeks(w); }}>{w === 1 ? '1 week' : `${w} weeks`}</button>)}
      {[1, 3].map(m => <button key={`m${m}`} className={s.button} type="button" aria-pressed={months === m} onClick={() => setMonths(m)}>{m === 1 ? 'This month' : `Last ${m} months`}</button>)}
    </div>
    {q.error ? <p className={`${s.state} ${s.error}`} role="alert">Outside calls unavailable: {q.error.message}</p> : null}
    {q.isPending ? <p className={s.state} role="status">Loading outside calls…</p> : null}
    {view ? <>
      <div className={s.grid} data-testid="outside-compare">
        {view.sides.map(side => <article className={s.card} key={side.name}>
          <header className={s.cardHeader}><h3>{side.name}</h3></header>
          {side.lines.map(line => <p className={s.sample} key={line}>{line}</p>)}
        </article>)}
      </div>
      {view.months ? <div data-testid="outside-monthly">
        {view.monthNote ? <p className={s.state}>{view.monthNote}</p> : null}
        {view.months.length ? view.months.map(month => <section key={month.key} aria-label={month.title} data-testid="outside-month">
          <h3>{month.title}</h3>
          <div className={s.grid}>{month.sides.map(side => <article className={s.card} key={side.name}>
            <header className={s.cardHeader}><h3>{side.name}</h3></header>
            {side.lines.map(line => <p className={s.sample} key={line}>{line}</p>)}
          </article>)}</div>
        </section>) : <p className={s.state}>No outside call in these months.</p>}
      </div> : null}
      {view.cards.length ? <div className={s.sessionGrid} data-testid="outside-call-list">
        {view.cards.map(card => <article className={s.sessionCard} key={card.id} data-result={card.tone} data-testid="outside-call">
          <strong>{card.title}</strong>
          <div className={s.chips}><span className={s.chip}>Outside call</span></div>
          <div className={s.sessionValues}>{card.lines.map(([k, v]) => <span key={k}>{k}: {v}</span>)}</div>
        </article>)}
      </div> : <p className={s.state}>No outside call pasted in this span.</p>}
    </> : null}
  </section>;
}
