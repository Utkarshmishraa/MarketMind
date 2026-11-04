'use client';
// T-2218 / T-2433 / T-2491 outside benchmark (Backtest › Paper) on the one layout: three cards in the Paper page's grid.
//   MarketMind vs outside calls  one tile per side (net after costs first, signed and coloured; calls and decided; the
//                                server's hit-rate words), for 1 / 4 / 12 weeks or this month / the last 3 months
//                                (per month, with which side made more per call); a tile opens its full words.
//   Add an outside call          paste one call, Check (the server's strict parser), Save exactly what was checked.
//   Outside calls                one row per pasted call (what happened on paper, net after costs); a row opens it.
// OUTSIDE CALL everywhere: followed on paper with MarketMind's fill and cost rules; never a MarketMind idea, never a
// recommendation, never counted in MarketMind's scores; no order is ever placed.
import {useState} from 'react';
import {Chip, useDrawer} from '@/components/ui';
import {useOutsideCalls} from '@/hooks/useOutsideCalls';
import {DEFAULT_OUTSIDE_SOURCE, OUTSIDE_LABEL, OUTSIDE_PROVENANCE, checkCall, checkView, compareView, saveCall} from './outside-calls';
import {bestPerCall, sideTile} from './paper-board';
import OutsideSourceField from './OutsideSourceField';
import GlanceRows from '@/components/ui/GlanceRows';
import own from '@/components/backtesting/BacktestScreens.module.css';

const toneOfCall = t => (t === 'good' ? 'gain' : t === 'bad' ? 'loss' : 'none');
const ABOUT = 'A call you paste from a channel, followed on paper with MarketMind’s fill and cost rules. Not a MarketMind idea; never counted in MarketMind’s scores. No order is ever placed.';
const bestRow = b => ({value: b.value, sentence: b.text});
const SPANS = [{id: 'w1', weeks: 1, months: 0, label: '1 week'}, {id: 'w4', weeks: 4, months: 0, label: '4 weeks'}, {id: 'w12', weeks: 12, months: 0, label: '12 weeks'},
  {id: 'm1', weeks: 4, months: 1, label: 'This month'}, {id: 'm3', weeks: 4, months: 3, label: 'Last 3 months'}];

/** One side as a tile: net first, then calls and decided, then the server's words; it opens the full words. */
function Tile({tile, lines, title}) {
  const drawer = useDrawer();
  return <button type="button" className={own.tile} data-testid="outside-tile" data-side={tile.name} title="Open its full figures"
    onClick={() => drawer.open({id: `outside:${title}:${tile.name}`, title: `${tile.name} · ${title}`, state: <Chip tone="dec">{OUTSIDE_LABEL}</Chip>,
      body: <ul className={own.list}>{lines.map(l => <li key={l} className={own.line}>{l}</li>)}</ul>})}>
    <span className={own.tileName}>{tile.name}</span>
    <span className={`${own.fig} ${own.big}`} data-tone={tile.tone}>{tile.netText}</span>
    <span className={own.dim}>{tile.sub}</span>
    {tile.perCall ? <span className={own.dim}>{tile.perCall}</span> : null}
  </button>;
}

function CallRows({cards}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="outside-call-list">{cards.map(card => {
    const facts = Object.fromEntries(card.lines);
    return <li key={card.id}><button type="button" className={`${own.row} ${own.srow}`} data-testid="outside-call" data-result={card.tone}
      onClick={() => drawer.open({id: `outside-call:${card.id}`, title: card.title, state: <Chip tone="dec">Outside call</Chip>,
        body: <dl className="ui-facts">{card.lines.map(([k, v]) => <div key={k} className="ui-fact"><dt>{k}</dt><dd>{v}</dd></div>)}</dl>})}>
      <span className={own.name}>{card.title}</span>
      <span className={own.fig} data-tone={toneOfCall(card.tone)}>{(facts['After costs, 1 lot'] || '—').split(' (')[0]}</span>
      <span className={own.dim}>{facts.Result} · {facts.Source}</span>
    </button></li>;
  })}</ul>;
}

/**
 * The three outside-call cards (grid cards for the Paper page). The span and the form are kept here; the read is the
 * one useOutsideCalls key per span (shared with the Paper KPIs at 4 weeks).
 */
export function useOutsideCallCards() {
  const [span, setSpan] = useState('w4');
  const pick = SPANS.find(s => s.id === span) || SPANS[1];
  const [form, setForm] = useState({text: '', source: DEFAULT_OUTSIDE_SOURCE, time: ''});
  const [checked, setChecked] = useState(null);     // {key, view} of the last check
  const [said, setSaid] = useState('');
  const [busy, setBusy] = useState(false);
  const q = useOutsideCalls(pick.weeks, pick.months);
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

  const label = <Chip tone="dec">{OUTSIDE_LABEL}</Chip>;
  const spanBar = <div className={own.seg} role="group" aria-label="Comparison span">
    {SPANS.map(s => <button key={s.id} type="button" className="ui-btn" aria-pressed={span === s.id} onClick={() => setSpan(s.id)}>{s.label}</button>)}
  </div>;
  const compare = {id: 'outside-compare', title: 'MarketMind vs outside calls', w: 2, urgency: 'info', chip: label, provenance: OUTSIDE_PROVENANCE, body: <section data-testid="outside-calls">
    {spanBar}
    {q.error ? <p className={own.said} data-ok="no" role="alert">Outside calls unavailable: {q.error.message}</p> : null}
    {q.isPending ? <p className={own.said} role="status">Loading outside calls…</p> : null}
    {view && !view.months ? <div className={own.tiles} data-testid="outside-compare">
      {view.sides.map(s => <Tile key={s.name} tile={sideTile(s.name, s.raw)} lines={s.lines} title={`last ${pick.weeks} ${pick.weeks === 1 ? 'week' : 'weeks'}`} />)}
    </div> : null}
    {view?.months ? <div data-testid="outside-monthly">
      {view.monthNote ? <GlanceRows scope="outside-months" rows={[{key: 'note', label: 'About these months', sentence: view.monthNote}]} /> : null}
      {view.months.length ? view.months.map(m => <section key={m.key} aria-label={m.title} data-testid="outside-month">
        <h3 className={own.sub}>{m.title}</h3>
        <div className={own.tiles}>{m.sides.map(s => <Tile key={s.name} tile={sideTile(s.name, s.raw, {month: true})} lines={s.lines} title={m.title} />)}</div>
        <GlanceRows scope={`outside-best-${m.key}`} testId="outside-best" rows={[{key: 'best', label: 'More per call', ...bestRow(bestPerCall(m.raw))}]} />
      </section>) : <p className={own.line}>No outside call yet</p>}
    </div> : null}
  </section>, footer: 'After costs, 1 lot, paper'};
  // T-2532: what an outside call is, in the card's drawer (its title); the face is the form
  const add = {id: 'outside-add', title: 'Add an outside call', urgency: 'info', chip: label,
    detail: <p className={own.line} data-testid="outside-add-about">{ABOUT}</p>, body: <>
    <div className={own.form}>
      <label className={own.wide}>Paste one call
        <textarea rows={2} value={form.text} onChange={edit('text')} data-testid="outside-call-text"
          placeholder="NIFTY 3 NOV 22750 CE above 219, target 250/270/300, SL 180, lot 65" />
      </label>
      <OutsideSourceField value={form.source} onChange={edit('source')} testId="outside-call-source" />
      <label>Called at (IST)
        <input type="text" inputMode="numeric" value={form.time} onChange={edit('time')} placeholder="now, or 10:40" maxLength={5} size={8} />
      </label>
      <button className="ui-btn" type="button" onClick={onCheck} disabled={busy || !form.text.trim()} data-testid="outside-call-check">Check</button>
      <button className="ui-btn" type="button" onClick={onSave} disabled={busy || !check?.ok} data-testid="outside-call-save"
        title={check?.ok ? 'Save exactly what is shown' : 'Check the call first'}>Save as outside call</button>
    </div>
    {check ? <div className={own.said} data-ok={check.ok ? 'yes' : 'no'} role="status" data-testid="outside-call-checked">
      {check.lines.map(line => <p key={line} className={own.line}>{line}</p>)}
    </div> : null}
    {said ? <p className={own.said} role="status">{said}</p> : null}
  </>};
  const calls = view?.cards || [];
  const listCard = {id: 'outside-list', title: 'Outside calls', urgency: 'info', count: view ? calls.length : null, chip: <Chip tone="dec">OUTSIDE CALL</Chip>, provenance: OUTSIDE_PROVENANCE,
    body: !view ? <p className={own.line} title={q.error ? 'The outside calls did not answer.' : undefined}>{q.error ? 'Not available' : 'Reading the outside calls…'}</p>
      : calls.length ? <CallRows cards={calls} /> : <p className={own.line}>None in this span</p>};
  return [compare, add, listCard];
}

