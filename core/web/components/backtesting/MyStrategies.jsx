'use client';
// T-1245 (owner 22 Oct: "user can also play along with their own strategies and apply their rules"): the "My
// strategies" tab of the Backtest page. A builder made of dropdowns from the server's catalogue (no formula text),
// a saved list with every version, and the night results the server computed on DEVELOPMENT data only. Everything
// here is RESEARCH / USER: never an alert, an idea, a Desk card or a trade, and never ranked against the families.
import {useMemo, useState} from 'react';
import {activeLimitReached, shareOrUnknown, strategyRuns} from './model';
import {Card, EmptyState, ErrorState, Loading, StatusChip} from '@/components/ui';
import {useOnThisPc} from '@/lib/app-access';
import {StrategyRefused, useSaveStrategy, useSetStrategyActive, useStrategyCatalogue, useUserStrategies,
  useUserStrategyResults} from '@/hooks/useUserStrategies';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './MyStrategies.module.css';
import rFormat from '@/lib/r-format.js';

const OP_WORDS = {'>': 'above', '<': 'below', '>=': 'at or above', '<=': 'at or below', crosses_above: 'crosses above', crosses_below: 'crosses below'};
const STATUS_WORDS = {COMPLETE: 'Complete', NO_DATA: 'No stored data', TIMED_OUT: 'Stopped at the time limit', FAILED: 'Failed', DEFERRED: 'Waiting for the night'};

/** Times in 5-minute steps between two HH:MM bounds (a dropdown, never typed). */
export function timeSteps(from, to) {
  const out = [];
  const [fh, fm] = from.split(':').map(Number);
  const [th, tm] = to.split(':').map(Number);
  for (let t = fh * 60 + fm; t <= th * 60 + tm; t += 5) out.push(`${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`);
  return out;
}

/** Multiples in 0.25 steps inside the server's bounds. */
export function steps([lo, hi], step = 0.25) {
  const out = [];
  for (let v = lo; v <= hi + 1e-9; v += step) out.push(Math.round(v * 100) / 100);
  return out;
}

function defaultOperand(cat, scale) {
  const ind = cat.indicators.find(i => (scale === 'price' ? i.scale === 'price' : i.scale !== 'price') && !i.unavailable);
  const op = {indicator: ind.id};
  for (const [k, values] of Object.entries(ind.params || {})) op[k] = values[Math.floor(values.length / 2)];
  return op;
}

function midpoint(cat, indicator) {
  const range = cat.indicators.find(i => i.id === indicator)?.value_range || [0, 100];
  return Math.round((range[0] + range[1]) / 2);
}

function newCondition(cat, kind = 'compare_indicator') {
  if (kind === 'compare_value') {
    const left = defaultOperand(cat, 'value');
    return {kind, left, op: '>', value: midpoint(cat, left.indicator)};
  }
  const ema = cat.indicators.find(i => i.id === 'ema');
  const right = ema ? {indicator: 'ema', length: ema.params.length.includes(21) ? 21 : ema.params.length[0]} : defaultOperand(cat, 'price');
  return {kind, left: {indicator: 'close'}, op: 'crosses_above', right};
}

export function blankSpec(cat) {
  return {name: '', instrument: cat.instruments[0], direction: 'CE', timeframe: cat.timeframes.includes('5m') ? '5m' : cat.timeframes[0],
    entry_from: '09:30', entry_until: '14:30', exit_by: '15:10', stop_atr: 1, target_r: 1.5, conditions: [newCondition(cat)]};
}

export function operandLabel(cat, op) {
  const ind = cat?.indicators.find(i => i.id === op.indicator);
  const args = ['length', 'period', 'multiplier'].filter(k => op[k] != null).map(k => op[k]);
  return `${ind?.label || op.indicator}${args.length ? `(${args.join(', ')})` : ''}`;
}

export function conditionText(cat, c) {
  const right = c.kind === 'compare_value' ? String(c.value) : operandLabel(cat, c.right);
  return `${operandLabel(cat, c.left)} ${OP_WORDS[c.op] || c.op} ${right}`;
}

function OperandPicker({cat, value, scale, onChange, label}) {
  const choices = cat.indicators.filter(i => (scale === 'price' ? i.scale === 'price' : i.scale !== 'price'));
  const ind = cat.indicators.find(i => i.id === value.indicator);
  return <span className={styles.operand}>
    <select aria-label={`${label} indicator`} value={value.indicator} onChange={e => {
      const next = cat.indicators.find(i => i.id === e.target.value);
      const op = {indicator: next.id};
      for (const [k, values] of Object.entries(next.params || {})) op[k] = values[Math.floor(values.length / 2)];
      onChange(op);
    }}>
      {choices.map(i => <option key={i.id} value={i.id} disabled={Boolean(i.unavailable)} title={i.unavailable || undefined}>{i.label}{i.unavailable ? ' (unavailable on an index)' : ''}</option>)}
    </select>
    {Object.entries(ind?.params || {}).map(([k, values]) => <select key={k} aria-label={`${label} ${k}`} value={value[k]} onChange={e => onChange({...value, [k]: Number(e.target.value)})}>
      {values.map(v => <option key={v} value={v}>{v}</option>)}
    </select>)}
  </span>;
}

function ConditionRow({cat, cond, index, onChange, onRemove, removable}) {
  const range = cond.kind === 'compare_value' ? cat.indicators.find(i => i.id === cond.left.indicator)?.value_range : null;
  return <li className={styles.condition} data-testid="strategy-condition">
    <span className={styles.condIndex}>{index + 1}.</span>
    <select aria-label={`Condition ${index + 1} type`} value={cond.kind} onChange={e => onChange(newCondition(cat, e.target.value))}>
      <option value="compare_indicator">Series vs series</option>
      <option value="compare_value">Indicator vs number</option>
    </select>
    <OperandPicker cat={cat} label={`Condition ${index + 1} left`} scale={cond.kind === 'compare_value' ? 'value' : 'price'} value={cond.left}
      onChange={left => onChange({...cond, left, ...(cond.kind === 'compare_value' && left.indicator !== cond.left.indicator ? {value: midpoint(cat, left.indicator)} : {})})} />
    <select aria-label={`Condition ${index + 1} comparator`} value={cond.op} onChange={e => onChange({...cond, op: e.target.value})}>
      {cat.comparators.map(op => <option key={op} value={op}>{OP_WORDS[op] || op}</option>)}
    </select>
    {cond.kind === 'compare_value'
      ? <input aria-label={`Condition ${index + 1} number`} type="number" inputMode="decimal" min={range?.[0]} max={range?.[1]} step="1" value={cond.value}
          onChange={e => onChange({...cond, value: e.target.value === '' ? '' : Number(e.target.value)})} />
      : <OperandPicker cat={cat} label={`Condition ${index + 1} right`} scale="price" value={cond.right} onChange={right => onChange({...cond, right})} />}
    {removable ? <button type="button" className={styles.link} onClick={onRemove} aria-label={`Remove condition ${index + 1}`}>Remove</button> : null}
  </li>;
}

function Builder({cat, editing, canWrite, onDone}) {
  const [spec, setSpec] = useState(() => (editing ? JSON.parse(JSON.stringify(editing.latest.spec)) : blankSpec(cat)));
  const save = useSaveStrategy();
  const set = patch => setSpec(s => ({...s, ...patch}));
  const entryTimes = timeSteps(cat.session.earliest_entry, cat.session.latest_entry);
  const exitTimes = timeSteps(cat.session.earliest_entry, cat.session.latest_exit);
  const problems = save.error instanceof StrategyRefused ? save.error.problems : save.error ? [save.error.message] : [];
  async function submit(e) {
    e.preventDefault();
    try {
      await save.mutateAsync({spec, strategyId: editing?.strategy_id});
      onDone();
    } catch { /* the refusal is shown below from save.error */ }
  }
  return <form className={styles.form} aria-label={editing ? `New version of ${editing.latest.name}` : 'New strategy'} onSubmit={submit}>
    <fieldset disabled={!canWrite || save.isPending}>
      <div className={styles.fields}>
        <label>Name<input required maxLength={60} value={spec.name} onChange={e => set({name: e.target.value})} placeholder="e.g. EMA21 cross with RSI" /></label>
        <label>Index<select value={spec.instrument} onChange={e => set({instrument: e.target.value})}>{cat.instruments.map(i => <option key={i}>{i}</option>)}</select></label>
        <label>Direction<select value={spec.direction} onChange={e => set({direction: e.target.value})}>
          {cat.directions.map(d => <option key={d} value={d}>{d === 'CE' ? 'CE (index rises)' : 'PE (index falls)'}</option>)}</select></label>
        <label>Timeframe<select value={spec.timeframe} onChange={e => set({timeframe: e.target.value})}>{cat.timeframes.map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Entries from<select value={spec.entry_from} onChange={e => set({entry_from: e.target.value})}>{entryTimes.map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Entries until<select value={spec.entry_until} onChange={e => set({entry_until: e.target.value})}>{entryTimes.map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Exit by<select value={spec.exit_by} onChange={e => set({exit_by: e.target.value})}>{exitTimes.map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Stop (× ATR 14 = 1R)<select value={spec.stop_atr} onChange={e => set({stop_atr: Number(e.target.value)})}>{steps(cat.stop_atr).map(v => <option key={v} value={v}>{v}</option>)}</select></label>
        <label>Target (R)<select value={spec.target_r} onChange={e => set({target_r: Number(e.target.value)})}>{steps(cat.target_r).map(v => <option key={v} value={v}>{v}</option>)}</select></label>
      </div>
      <GlanceRows scope="builder" rows={[{key: 'rule', label: 'Conditions', value: 'All on one bar', sentence: HELP.conditions}]} />
      <ol className={styles.conditions}>
        {spec.conditions.map((c, i) => <ConditionRow key={i} cat={cat} cond={c} index={i} removable={spec.conditions.length > 1}
          onChange={next => set({conditions: spec.conditions.map((x, j) => (j === i ? next : x))})}
          onRemove={() => set({conditions: spec.conditions.filter((_, j) => j !== i)})} />)}
      </ol>
      <div className={styles.actions}>
        {spec.conditions.length < cat.max_conditions ? <button type="button" onClick={() => set({conditions: [...spec.conditions, newCondition(cat)]})}>Add condition</button> : null}
        <button type="submit" className={styles.primary}>{save.isPending ? 'Saving…' : editing ? 'Save as new version' : 'Save strategy'}</button>
        {editing ? <button type="button" className={styles.link} onClick={onDone}>Cancel</button> : null}
      </div>
    </fieldset>
    {problems.length ? <div role="alert" className={styles.problems} data-testid="strategy-problems"><strong>Not saved:</strong><ul>{problems.map(p => <li key={p}>{p}</li>)}</ul></div> : null}
  </form>;
}

const r = v => rFormat.rText(v, {unknown: 'unknown'});   // T-2155: the one R text
// T-2532 (owner 31 Oct, "rows of sentences"): the help sentences, each one click away from a short glance row
const HELP = Object.freeze({
  conditions: 'All conditions must hold on the same closed bar. The first signal of a day enters at the next bar’s open.',
  noRun: 'No night run yet: an active strategy is replayed after tonight’s backtest.',
  label: 'Your own rules are replayed on development data only; they never become an alert or a trade.',
  empty: 'Build one above; it is replayed at night once you activate it.',
});

function RunFacts({run}) {
  if (!run) return <GlanceRows scope="run-none" rows={[{key: 'none', label: 'Night run', value: 'None yet', sentence: HELP.noRun}]} />;
  const res = run.result || {};
  const dev = res.split?.development;
  return <div data-testid="strategy-run">
    <p className={styles.runHead}><StatusChip state="RESEARCH" detail={`night of ${run.night}`} /> <span>{STATUS_WORDS[run.status] || 'Result status not available'} · version {run.version}</span></p>
    {run.status === 'COMPLETE' || run.status === 'TIMED_OUT' ? <dl className={styles.facts}>
      <div><dt>Trades</dt><dd>{res.trades ?? 'unknown'}</dd></div>
      <div><dt>Sessions</dt><dd>{res.sessions ?? 'unknown'}</dd></div>
      <div><dt>Target first</dt><dd>{shareOrUnknown(res.target_rate)}</dd></div>
      <div><dt>Mean</dt><dd>{r(res.mean_r)}</dd></div>
      <div><dt>95% range</dt><dd>{res.mean_r_ci95?.[0] == null ? 'too few sessions' : `${r(res.mean_r_ci95[0])} to ${r(res.mean_r_ci95[1])}`}</dd></div>
    </dl> : null}
    {/* T-2532: the result's reason, the data it used and its basis as glance rows (each sentence in the drawer) */}
    <GlanceRows scope={`run-${run.strategy_id || run.night}`} rows={[
      ...(run.status === 'COMPLETE' || run.status === 'TIMED_OUT' ? [] : [{key: 'reason', label: 'Result', value: 'None', sentence: res.reason || 'No result for this night.'}]),
      ...(dev ? [{key: 'dev', label: 'Development data', value: `${res.split.development_sessions} sessions`,
        sentence: `Development data ${dev[0]} to ${dev[1]} (${res.split.development_sessions} sessions); ${res.split.holdout_sessions_excluded} holdout sessions never looked at.`}] : []),
      ...(res.basis ? [{key: 'basis', label: 'How it is scored', sentence: res.basis}] : []),
    ]} />
  </div>;
}

function StrategyCard({cat, s, run, canWrite, onEdit, limitReached}) {
  const toggle = useSetStrategyActive();
  const error = toggle.error ? (toggle.error.problems || [toggle.error.message]).join('; ') : '';
  return <Card title={s.latest.name} id={`strategy-${s.strategy_id}`}
    state={<StatusChip state={s.active ? 'ACTIVE' : 'OFF'} label={s.active ? 'ACTIVE' : 'OFF'} detail={s.active ? 'replayed each night' : 'not replayed'} />}
    meta={`${s.latest.spec.instrument} · ${s.latest.spec.direction} · ${s.latest.spec.timeframe}`}
    actions={canWrite ? <>
      <button type="button" onClick={onEdit}>Edit</button>
      <button type="button" disabled={toggle.isPending || (!s.active && limitReached)} title={!s.active && limitReached ? 'At most 5 active strategies' : undefined}
        onClick={() => toggle.mutate({strategyId: s.strategy_id, active: !s.active})}>{s.active ? 'Deactivate' : 'Activate'}</button>
    </> : null}
    footer={<details><summary>{s.versions.length} version{s.versions.length === 1 ? '' : 's'}</summary>
      <ol className={styles.versions}>{s.versions.map(v => <li key={v.version}>v{v.version} · saved {v.created_at.slice(0, 16).replace('T', ' ')} UTC · {v.name}</li>)}</ol></details>}>
    <GlanceRows scope={`strategy-${s.strategy_id}`} rows={[{key: 'times', label: 'Exit by', value: s.latest.spec.exit_by, title: s.latest.name,
      sentence: `Entries ${s.latest.spec.entry_from}–${s.latest.spec.entry_until}, exit by ${s.latest.spec.exit_by} · stop ${s.latest.spec.stop_atr}× ATR, target ${s.latest.spec.target_r} R`}]} />
    <ul className={styles.rules} aria-label="Conditions">{s.latest.spec.conditions.map((c, i) => <li key={i}>{conditionText(cat, c)}</li>)}</ul>
    {error ? <p role="alert" className={styles.problems}>{error}</p> : null}
    <RunFacts run={run} />
  </Card>;
}

export default function MyStrategies() {
  const catalogue = useStrategyCatalogue();
  const list = useUserStrategies();
  const results = useUserStrategyResults();
  const onPc = useOnThisPc();
  const [editing, setEditing] = useState(null);     // null = new strategy form; a strategy = its new-version form
  const [formKey, setFormKey] = useState(0);
  const latestRun = useMemo(() => strategyRuns(results.data?.runs), [results.data]);
  const cat = catalogue.data;
  const strategies = list.data?.strategies || [];
  const limitReached = activeLimitReached(list.data);
  return <section className={styles.wrap} aria-label="My strategies" data-testid="my-strategies">
    <div className={styles.banner} data-testid="my-strategies-label"><StatusChip state="RESEARCH" label="RESEARCH · USER" />
      <GlanceRows scope="my-label" rows={[{key: 'label', label: 'Your rules', value: 'Never a trade', sentence: cat?.label || HELP.label}]} /></div>
    {catalogue.isPending ? <Loading label="Loading the strategy builder" /> : catalogue.isError ? <ErrorState title="Strategy builder unavailable" message={catalogue.error.message} /> : <Card title={editing ? `Edit ${editing.latest.name}` : 'Build a strategy'}
      meta={onPc === false ? 'Saving on this PC only' : `At most ${cat.max_active} replayed each night`}>
      <Builder key={`${editing?.strategy_id || 'new'}-${formKey}`} cat={cat} editing={editing} canWrite={onPc === true}
        onDone={() => { setEditing(null); setFormKey(k => k + 1); }} />
    </Card>}
    {list.isPending ? <Loading label="Loading your strategies" /> : list.isError ? <ErrorState title="Your strategies are unavailable" message={list.error.message} />
      : !strategies.length ? <EmptyState title="No strategies saved yet"><GlanceRows scope="my-empty" rows={[{key: 'how', label: 'Build one above', sentence: HELP.empty}]} /></EmptyState>
        : <div className={styles.cards} data-testid="my-strategy-cards">
          <GlanceRows scope="my-active" rows={[{key: 'active', label: 'Active', value: `${list.data.active} of ${list.data.max_active}`,
            sentence: `${list.data.active} of ${list.data.max_active} active · results are never ranked against the idea families.`}]} />
          {results.isError ? <ErrorState title="Night results unavailable" message={results.error.message} /> : null}
          {strategies.map(s => <StrategyCard key={s.strategy_id} cat={cat} s={s} run={latestRun[s.strategy_id]} canWrite={onPc === true}
            limitReached={limitReached} onEdit={() => setEditing(s)} />)}
        </div>}
  </section>;
}
