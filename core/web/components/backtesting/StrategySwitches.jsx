'use client';
// T-3635 (owner 15 Nov 2026): the switch moved into the My strategies table (MyStrategyCards); the one list of every setup and
// research rule is gone (research rules: ./ResearchFamilies). T-3426 (owner 13 Nov 2026): a setup's button flips its switch
// (POST /api/ideas/ui-prefs/switches/strategy.<FAMILY>, owner only): off at any time, on only after market hours; a refusal
// shows the server's reason under it. Nothing here approves, sizes or places a trade.
import {useState} from 'react';
import {istClock, istDateWeekday} from '@/lib/ist-format';
import {saveSwitch} from '@/components/system/EverySetting';
import css from './StrategySwitches.module.css';

/** Who changed a switch and when, in a plain line ('' when it was never changed here). */
export function changedLine(sw) {
  if (!sw?.set_at) return 'From the settings file: not changed here yet.';   // a tooltip, never a row line (T-3635)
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

/** T-3635: the Monitoring cell of a My strategies row: the button, its last change as the tooltip, the server's refusal under it. */
export function SwitchButton({row, onSaved, save = saveSwitch, paper = false}) {
  const [msg, setMsg] = useState({text: '', tone: ''});
  const [busy, setBusy] = useState(false);
  const flip = async () => {
    setBusy(true);
    setMsg(await flipSwitch(row, save, onSaved));
    setBusy(false);
  };
  // a setup held to paper never reads "Alerts on": its button names what pressing it does
  const word = paper ? (row.on ? 'Switch off' : 'Switch on') : (row.on ? 'Alerts on' : 'Alerts off');
  const label = paper ? `${row.name}: paper only, ${row.on ? 'switch off' : 'switch on'}` : `${row.name}: live alerts ${row.on ? 'on, switch off' : 'off, switch on'}`;
  return <>
    <button type="button" className={`ui-btn ${css.swToggle}`} aria-pressed={row.on} disabled={busy} data-testid="switch-toggle"
      title={changedLine(row.switch)} aria-label={label} onClick={flip}>{word}</button>
    {msg.text ? <p role="status" className={css.swNote} data-tone={msg.tone || undefined} data-testid="switch-message">{msg.text}</p> : null}
  </>;
}
