'use client';
// Owner 15 Nov 2026: the "Chance to recover by expiry" card, on Trades > Strategies (each strategy and single leg) and
// Trades > Open (the selected position). Every figure is the trades service's (math.recovery of the strategy workbench
// read, re-read on the Trades cadence in session); this file only words it (recovery-words.js). Off-market it shows the
// last good values with their time. Market-implied odds, never a forecast; information only, no order control.
import styles from './Strategies.module.css';
import {useStrategyWorkbench} from '@/hooks/useStrategyWorkbench';
import {INFO_LINE, RECOVERY_TITLE, recoveryWords} from './recovery-words';

/** `head` false: the card around it already carries the title (UI spec TO9: Trades › Open said it twice). */
export function RecoveryBody({recovery, name, head = true}) {
  const words = recoveryWords(recovery, name);
  if (!words) return null;
  return <div data-testid="recovery-card" data-state={recovery.state} data-market={recovery.market_open === false ? 'closed' : 'open'}>
    {head ? <p className={styles.head}>{RECOVERY_TITLE}</p> : null}
    {words.status ? <p className={styles.dim} data-testid="recovery-status">{words.status}</p> : null}
    {words.unavailable ? <p className={styles.dim} data-testid="recovery-unknown">{words.unavailable}</p> : null}
    {words.lines.length ? <ul data-testid="recovery-lines">{words.lines.map(l => <li key={l.key} data-line={l.key}>{l.text}
      {l.label ? <small className={styles.dim}> · {l.label}</small> : null}</li>)}</ul> : null}
    {words.moves.length ? <ul data-testid="recovery-moves">{words.moves.map(l => <li key={l.key} data-line={l.key}>{l.text}</li>)}</ul> : null}
    {words.basis ? <p className={styles.dim}>Average day&apos;s range: {words.basis}.</p> : null}
    <p className={styles.dim}>{INFO_LINE}</p>
  </div>;
}

/** The workbench entry that holds an open position: its own single leg, else the strategy it is grouped in (said so). */
export function recoveryOf(workbench, positionId) {
  const id = String(positionId ?? '');
  if (!workbench || !id) return null;
  const holds = s => (s?.legs || []).some(leg => leg?.ref_kind === 'PERSONAL_LEG' && String(leg.leg_ref) === id);
  const single = (workbench.single_legs || []).find(holds);
  if (single) return {recovery: single.math?.recovery || null, underlying: single.underlying || null, grouped: false};
  const group = (workbench.strategies || []).find(holds);
  return group ? {recovery: group.math?.recovery || null, underlying: group.underlying || null, grouped: true} : null;
}

/** Trades > Open: the selected position's card (reads the same workbench query as Trades > Strategies). */
export default function PositionRecovery({positionId}) {
  const {data, loading, error} = useStrategyWorkbench(true);
  if (loading) return <p className={styles.dim}>Reading…</p>;
  if (error) return <p className={styles.dim} data-testid="recovery-unknown">Not known: {error}.</p>;
  const found = recoveryOf(data, positionId);
  if (!found?.recovery) return <p className={styles.dim} data-testid="recovery-unknown">Not read for this position.</p>;
  return <div className={styles.scope}>
    {found.grouped ? <p className={styles.dim}>For the strategy this position is grouped in.</p> : null}
    <RecoveryBody recovery={found.recovery} name={found.underlying} head={false} />
  </div>;
}
