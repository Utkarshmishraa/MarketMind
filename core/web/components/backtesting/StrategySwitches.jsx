'use client';
// T-3426 (owner 13 Nov 2026 00:00: "the strategies and rules the system found stay in order as cards, every card with a
// button to turn it on or off from the UI"): Backtest › Results "Strategies and rules". The server lists every live My
// strategy and research rule in one stable order (priority, then grade, then name: core/ideas/backtest_view_parts.py
// switch_list, read with GET /api/ideas/backtest/view/my-strategies, owner only); this card keeps that order. A setup's
// button flips its switch (POST /api/ideas/ui-prefs/switches/strategy.<FAMILY>, owner only): off at any time, on only after
// market hours; a refusal shows the server's reason on the row. A research rule raises no alert, so its row says why it has
// no switch. Nothing here approves, sizes or places a trade.
import {useState} from 'react';
import {istClock, istDateWeekday} from '@/lib/ist-format';
import {saveSwitch} from '@/components/system/EverySetting';
import css from './StrategySwitches.module.css';

const GRADE_TONE = {PROVEN: 'ok', 'SMALL EDGE': 'dec', 'NO EDGE': 'act'};
export const SWITCHES_HELP = 'Every setup and research rule, the ones with priority first, then by grade and name. A setup that is on and has an edge '
  + 'in the backtest gets priority: first on the Desk and always notified. Off works at any time; on only after market hours. Only you can switch.';

/** Who changed a switch and when, in a plain line ('' when it was never changed here). */
export function changedLine(sw) {
  if (!sw?.set_at) return 'From the settings file: not changed here yet.';
  const was = sw.previous === true ? ' (was On)' : sw.previous === false ? ' (was Off)' : '';
  return `Changed ${istDateWeekday(sw.set_at)} ${istClock(sw.set_at)} IST by ${sw.set_by || 'the owner'}${was}.`;
}

/** One flip of a setup's switch: posts the opposite value through `save` (saveSwitch: owner only) and returns the row's line,
 *  the server's own words when it refused (a viewer, or on inside market hours). */
export async function flipSwitch(row, save, onSaved) {
  const next = row.on ? 'off' : 'on';
  try {
    await save(row.switch.name, next);
  } catch (err) {
    return {text: err instanceof Error ? err.message : 'Not changed', tone: 'act'};
  }
  if (onSaved) await onSaved();
  return {text: `Saved: ${next}. It applies within a minute, no deploy.`, tone: ''};
}

function SwitchButton({row, onSaved, save}) {
  const [msg, setMsg] = useState({text: '', tone: ''});
  const [busy, setBusy] = useState(false);
  const flip = async () => {
    setBusy(true);
    setMsg(await flipSwitch(row, save, onSaved));
    setBusy(false);
  };
  return <>
    <button type="button" className={`ui-btn ${css.swToggle}`} aria-pressed={row.on} disabled={busy} data-testid="switch-toggle"
      aria-label={`${row.name}: ${row.on ? 'on, switch off' : 'off, switch on'}`} onClick={flip}>{row.on ? 'On' : 'Off'}</button>
    {msg.text ? <p role="status" className={css.swNote} data-tone={msg.tone || undefined} data-testid="switch-message">{msg.text}</p> : null}
  </>;
}

/** The rows in the server's order, each with its grade, priority chip and switch (or the reason it has none). */
export function SwitchList({rows, onSaved, save = saveSwitch}) {
  return <ul className={css.swList} data-testid="strategy-switches">
    {rows.map(r => <li key={`${r.kind}:${r.key}`} className={css.swRow} data-testid="switch-row" data-key={r.key} data-kind={r.kind}
      data-on={r.on ? 'yes' : 'no'}>
      <div>
        <p className={css.swName}>{r.name}</p>
        <span className={css.swChips}>
          {r.priority ? <span className="ui-chip" data-tone="ok" title={r.priority.evidence} data-testid="switch-priority">{r.priority.label}</span> : null}
          <span className="ui-chip" data-tone={GRADE_TONE[r.grade] || 'mute'}>{r.grade_word}</span>
          <span className="ui-chip" data-tone="mute">{r.kind === 'rule' ? 'Research rule' : 'My strategy'}</span>
        </span>
      </div>
      {r.switch ? <SwitchButton row={r} onSaved={onSaved} save={save} /> : <span className="ui-chip" data-tone="mute">No switch</span>}
      <p className={css.swNote} data-testid="switch-note">{r.switch ? changedLine(r.switch) : r.reason}</p>
    </li>)}
  </ul>;
}

/** The card from the my-strategies read `q` (its switch_list); `onSaved` re-reads it after a flip. */
export function switchesCard(q, onSaved) {
  const base = {id: 'strategy-switches', title: 'Strategies and rules', w: 3, help: SWITCHES_HELP};
  if (q.isPending) return {...base, urgency: 'watch', body: <p className="ui-state" role="status">Loading…</p>};
  if (q.isError) return {...base, urgency: 'watch', state: 'na', reason: `Could not be read: ${q.error.message}`};
  const rows = q.data?.switch_list;
  if (!Array.isArray(rows)) return {...base, urgency: 'watch', state: 'na', reason: `Could not be read: ${q.data?.parts?.my_strategies?.reason || 'no reason given'}`};
  const priority = rows.filter(r => r.priority).length;
  const on = rows.filter(r => r.on).length;
  return {...base, urgency: priority ? 'act' : 'watch', count: rows.length,
    chip: <span className="ui-chip" data-tone={priority ? 'ok' : 'info'} data-testid="strategy-switches-chip">{`${priority} priority · ${on} on`}</span>,
    body: rows.length ? <SwitchList rows={rows} onSaved={onSaved} />
      : <p className="ui-state">No setup or research rule found yet.</p>,
    footer: 'Owner only · off any time, on after market hours'};
}
