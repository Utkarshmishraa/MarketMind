'use client';
// A family's rules and live record from the strategy register (lib/strategy-register.ts registerView), moved here from the
// old register cards (owner 22 Oct 2026; T-3273: the register is a part of each family's detail): its facts as glance rows,
// the owner's go-live button per backtest side (T-2873: off by default, disabled with the reason until the side holds a
// passing certificate, a confirm step, then the state after; POST /api/ideas/backtest/go-live, owner only; never an
// order) and its rule changes. Read only otherwise.
import {useState} from 'react';
import GlanceRows from '@/components/ui/GlanceRows';
import {goLivePath, STAGE_SHORT} from '@/lib/strategy-register';
import {postAction} from './ResearchLoop';
import styles from './StrategyRegister.module.css';

const join = parts => parts.filter(Boolean).join(' · ');

/** One rule set's facts as glance rows (a short answer each); every line is the row's sentence in the drawer. */
export function strategyRows(row) {
  const {live, backtest, shadow, trend, evidence, status} = row;
  return [
    {key: 'result', testId: 'strategy-result', label: 'Result', value: row.result, sentence: row.resultWhy},
    {key: 'sample', testId: 'strategy-sample', label: 'Sample', value: row.sample, sentence: row.sampleWhy},
    ...(status ? [{key: 'status', testId: 'strategy-status', label: 'Status', value: status.short, sentence: status.why},
      {key: 'next', testId: 'strategy-next', label: 'Next step', value: status.nextShort, level: status.owner ? 'act' : undefined, sentence: status.next}] : []),
    {key: 'stage', label: 'Stage', value: STAGE_SHORT[row.stage] || 'Not known', sentence: join([row.stageWords, row.stageReason])},
    {key: 'live', testId: 'live-line', label: 'Live paper result', value: live.short, sentence: live.line},
    {key: 'trend', testId: 'trend-line', label: 'Change vs previous rules', value: trend.short, level: trend.state === 'DEGRADING' ? 'watch' : undefined,
      sentence: join([trend.line, trend.basis])},
    ...(status && !backtest.sides.length ? [] : [{key: 'backtest', testId: 'backtest-line', label: 'Backtest', value: backtest.short,
      sentence: join([...backtest.sides.map(s => `${s.side}: ${s.line} · ${s.result}`), backtest.line])}]),
    ...(backtest.hold ? [{key: 'hold', testId: 'hold-line', label: 'Hold', value: backtest.hold.short, sentence: backtest.hold.text}] : []),
    {key: 'shadow', testId: 'shadow-line', label: 'Watched', value: shadow.short, sentence: join([shadow.line, shadow.ledgerLine])},
    {key: 'evidence', testId: 'evidence-line', label: 'Evidence', value: evidence.short,
      sentence: join([evidence.classLine, evidence.registryLine, evidence.edgeLine, evidence.edgeTitle])},
    {key: 'version', label: 'Rule version', value: row.version, sentence: join([row.label, `rules ${row.version}`])},
  ];
}

/** How the rules were changed, newest first (config/rule_changelog.yaml). */
export function RuleChanges({entries = [], missing = false}) {
  return <details className={styles.improve} data-testid="improvement-log">
    <summary title={missing ? 'The current rule version is not recorded in the rule changelog.' : undefined}>Rule changes ({entries.length}){missing ? ' · version not recorded' : ''}</summary>
    {entries.length ? <ol className={styles.improveList}>{entries.map(e => <li key={e.key} title={e.title} data-version={e.to}>
      <div><b>{e.date}</b> <span className={styles.mu}>{e.from ? 'changed' : 'first recorded'}</span></div>
      <div>{e.what}</div><div className={styles.mu}>Why: {e.why}</div><div className={styles.mu}>Approved: {e.approval}</div>
    </li>)}</ol> : <p className={styles.note}>No rule change recorded.</p>}
  </details>;
}

const SWITCH_WORDS = {ON: 'Go-live is now on.', OFF: 'Go-live is now off.'};

/** One confirmed press: POST the side's action with confirm, then the server's switch after it in words (or its refusal).
 *  Nothing is sent for a view that cannot be pressed. */
export async function pressGoLive(family, side, view, post = postAction) {
  if (!view?.canPress || !view.action) return view?.reason || 'Not done';
  try {
    const got = await post(goLivePath(family, side), {action: view.action, confirm: true});
    return SWITCH_WORDS[got?.owner_go_live?.switch] || 'Done.';
  } catch (err) { return err instanceof Error ? err.message : 'Not done'; }
}

/** The owner go-live button of one backtest side. A press asks to confirm first; a viewer sees the state, never the button. */
export function GoLive({family, side, view, owner, onChanged, post = postAction, initialAsking = false}) {
  const [asking, setAsking] = useState(initialAsking);
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const press = async () => {
    setBusy(true);
    setMsg(await pressGoLive(family, side, view, post));
    if (onChanged) await onChanged();
    setBusy(false);
    setAsking(false);
  };
  return <div className={styles.goLive} data-testid="go-live" data-go-live={`${family}-${side}`} data-on={view.on ? 'true' : 'false'}>
    <span><b>{side} go-live:</b> {view.state}</span>
    {view.reason ? <span className={styles.mu} data-testid="go-live-reason" title={view.reason}> · {view.reason.split(':')[0]}</span> : null}
    {owner ? (asking ? <span role="group" aria-label="Confirm go-live change">
      <span className={styles.mu} data-testid="go-live-confirm"> {view.confirm} </span>
      <button type="button" className="ui-btn" data-testid="go-live-yes" disabled={busy} onClick={press}>Yes, {view.label.toLowerCase()}</button>{' '}
      <button type="button" className="ui-btn" data-testid="go-live-cancel" disabled={busy} onClick={() => setAsking(false)}>Cancel</button>
    </span> : <button type="button" className="ui-btn" data-testid="go-live-button" disabled={!view.canPress}
      title={view.reason || 'You only; viewers cannot change it. Never an order.'} onClick={() => { setMsg(''); setAsking(true); }}>{view.label}</button>) : null}
    {msg ? <span role="status" className={styles.mu} data-testid="go-live-status"> {msg}</span> : null}
  </div>;
}

/** A family's register block: glance rows, the go-live button of its own side, its rule changes. */
export function FamilyRules({row, side, owner, onChanged}) {
  return <div className={styles.strategyBody} data-family={row.id} data-stage={row.stage}>
    <GlanceRows scope={`register-${row.id}`} label={row.label} rows={strategyRows(row)} />
    {row.backtest.sides.filter(sd => sd.goLive && sd.basis !== 'RECENT_ONLY' && (!side || sd.side === side))
      .map(sd => <GoLive key={sd.side} family={row.id} side={sd.side} view={sd.goLive} owner={owner} onChanged={onChanged} />)}
    <RuleChanges entries={row.changelog} missing={row.changelogMissing} />
  </div>;
}
