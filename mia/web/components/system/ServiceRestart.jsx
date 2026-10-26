'use client';
// T-1519: the restart help of a failing service (System › Health). The card's footer carries a "Restart…" button (and
// the watchdog's last answer); it opens the drawer with why the service is failing, what a restart does and costs, the
// exact command with a copy button, and a Restart button behind a confirm dialog. The drawer body reads the board and
// the restart state itself, so it stays live while open. The button only ASKS: the request goes through the web write
// proxy to decisions, which records it; the host watchdog decides and runs it, and its answer (done / refused with the
// reason / failed) shows here. Nothing here runs a command or touches an order.
import {useEffect, useRef, useState} from 'react';
import {copyPlainText} from '@/lib/clipboard';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useRequestRestart, useRestartState} from '@/hooks/useServiceRestart';
import {holdsTypedText, useDrawer} from '@/components/ui';
import {confirmText, restartPanel} from './restart-model';
import {serviceCards} from './system-screens';
import styles from './SystemScreens.module.css';

function CopyCommand({command}) {
  const [state, setState] = useState('idle');
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = () => copyPlainText(command).then(() => setState('done'), () => setState('manual')).finally(() => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState('idle'), 2000);
  });
  return <p className={styles.command}>
    <code data-testid="restart-command">{command}</code>
    <button type="button" className={styles.btn} onClick={copy} data-copy-state={state} aria-label={`Copy the command ${command}`}>
      {state === 'done' ? 'Copied' : state === 'manual' ? 'Copy failed - select and copy' : 'Copy'}</button>
  </p>;
}

function ConfirmDialog({panel, onClose}) {
  const ref = useRef(null);
  const words = confirmText(panel);
  const [reason, setReason] = useState(panel.cause[0] || '');
  const [ticked, setTicked] = useState(false);
  const ask = useRequestRestart();
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open && typeof dialog.showModal === 'function') dialog.showModal();
  }, []);
  const ready = reason.trim().length >= 3 && (!words.needsTick || ticked) && !ask.isPending;
  const submit = event => {
    event.preventDefault();
    if (!ready) return;
    ask.mutate({service: panel.name, reason: reason.trim().slice(0, 200), confirm_in_session: words.needsTick && ticked},
      {onSuccess: () => onClose()});
  };
  return <dialog ref={ref} className={styles.dialog} aria-labelledby={`restart-title-${panel.name}`} data-testid="restart-dialog"
    onCancel={onClose} onClose={onClose} onClick={event => {   // T-1942: a click on the backdrop closes, unless a reason was typed
      const box = ref.current;
      if (!box || event.target !== box) return;
      const r = box.getBoundingClientRect();
      const outside = event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
      if (outside && !holdsTypedText(box)) onClose();
    }}>
    <form method="dialog" onSubmit={submit}>
      <h3 id={`restart-title-${panel.name}`} className={styles.sub}>{words.title}</h3>
      <p className={styles.line} data-testid="restart-dialog-cost"><b>Cost: </b>{words.cost}</p>
      {words.budget ? <p className={styles.line}>{words.budget}</p> : null}
      <label className={styles.line} htmlFor={`restart-reason-${panel.name}`}>Why (kept in the incident log)</label>
      <input id={`restart-reason-${panel.name}`} className={styles.search} value={reason} maxLength={200}
        onChange={e => setReason(e.target.value)} />
      {words.needsTick ? <label className={styles.tick}>
        <input type="checkbox" checked={ticked} onChange={e => setTicked(e.target.checked)} data-testid="restart-in-session-confirm" />
        <span>{words.tick}</span></label> : null}
      {ask.isError ? <p role="alert" className={styles.warn} data-testid="restart-request-error">{ask.error.message}</p> : null}
      <p className={styles.actions}>
        <button type="button" className={styles.btn} onClick={onClose}>Cancel</button>
        <button type="submit" className={styles.btnDanger} disabled={!ready}>{ask.isPending ? 'Asking…' : `Restart ${panel.name}`}</button>
      </p>
    </form>
  </dialog>;
}

function RestartBody({panel}) {
  const [open, setOpen] = useState(false);
  return <section className={styles.restart} data-testid={`restart-${panel.name}`} aria-label={`Restart ${panel.name}`}>
    {panel.cause.length ? <><h4 className={styles.sub}>Why</h4>
      <ul className={styles.causes} data-testid="restart-cause">{panel.cause.map(c => <li key={c}>{c}</li>)}</ul></> : null}
    <h4 className={styles.sub}>What a restart does and costs</h4>
    <p className={styles.line} data-testid="restart-cost">{panel.cost}</p>
    {panel.freeze === 'no freeze today' ? <p className={styles.line} data-testid="restart-freeze">No freeze today.</p> : null}
    {panel.result ? <p className={styles.line} role="status" data-tone={panel.result.tone} data-outcome={panel.result.outcome}
      data-testid="restart-result">{panel.result.text}</p> : null}
    <h4 className={styles.sub}>By hand (PowerShell on the PC)</h4>
    <CopyCommand command={panel.command} />
    {panel.unavailable ? <p className={styles.warn} data-testid="restart-unavailable">{panel.unavailable}</p> : null}
    <button type="button" className={styles.btnDanger} disabled={!panel.available} onClick={() => setOpen(true)}>Restart {panel.name}…</button>
    {open ? <ConfirmDialog panel={panel} onClose={() => setOpen(false)} /> : null}
  </section>;
}

/** The drawer body: reads the board and the restart state itself (shared query keys), so it stays live while open. */
export function RestartHelp({name}) {
  const board = useOpsBoard();
  const restarts = useRestartState();
  const svc = serviceCards(board.data).find(s => s.id === `svc-${name}`);
  const panel = svc ? restartPanel(svc, restarts.data, {now: Date.now(), stateError: restarts.isError && !restarts.data}) : null;
  if (!panel) {
    return <p className="ui-state" role="status" data-testid={`restart-${name}`}>
      {svc ? `${svc.title} is running: nothing to restart.` : 'Reading the operations board…'}</p>;
  }
  return <RestartBody panel={panel} />;
}

const SHORT = {pending: 'waiting', done: 'done', refused: 'refused', failed: 'failed'};

/** The card header's opener (beside the state chip, always in view): "Restart…", or "Restart · <the watchdog's answer>". */
export function RestartOpener({panel, title}) {
  const drawer = useDrawer();
  if (!panel) return null;
  const word = panel.result ? SHORT[panel.result.outcome] || panel.result.outcome : null;
  return <button type="button" className={`ui-btn ${styles.opener}`} data-testid={`restart-open-${panel.name}`}
    data-outcome={panel.result?.outcome || undefined} data-tone={panel.result?.tone || 'crit'}
    title={panel.result ? panel.result.text : `Why ${title} is failing, what a restart costs, the command, and Restart`}
    onClick={() => drawer.open({id: `restart:${panel.name}`, title: `Restart ${title}`, body: <RestartHelp name={panel.name} />})}>
    {word ? `Restart · ${word}` : 'Restart…'}</button>;
}
