'use client';
// T-3293 (owner 11 Nov 2026: the old TEST time slider, back for a replayed day): one slider over the minutes of a Test a
// day run at which something happened; the list shows the Desk as it stood at that minute (desk-view-model rowsAt). The
// last step is the whole day. Presentation only: a replay is SIMULATED and nothing here orders anything.
import {istClock} from '@/lib/ist-format';
import styles from './DeskView.module.css';

export default function ReplaySlider({steps, at, onAt}) {
  if (!steps?.length) return null;
  const i = at == null ? steps.length - 1 : Math.max(0, steps.indexOf(at));
  const when = istClock(new Date(steps[i]).toISOString());
  return <label className={styles.dim} data-testid="replay-slider">
    {`Replay time ${when}${i === steps.length - 1 ? ' (whole day)' : ''} `}
    <input type="range" aria-label="Replay time" min={0} max={steps.length - 1} step={1} value={i}
      onChange={e => { const k = Number(e.target.value); onAt(k === steps.length - 1 ? null : steps[k]); }} />
  </label>;
}
