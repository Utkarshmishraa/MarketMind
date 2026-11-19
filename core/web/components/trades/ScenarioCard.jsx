'use client';
// T-3771 slice: the "What if" card on Trades > Today. You choose how far the prices move, how much implied volatility
// changes and how many trading days pass; the card says what your open positions would be worth then. Every figure is
// the trades service's (core/trades/scenario.py, GET /api/trades/personal/portfolio-risk/scenario) and is a SIMULATION:
// labelled so, with what it leaves out. Nothing is read until you press the button (the choices are yours, not a
// default), the limits of each field come from the read itself, and nothing here places, changes or blocks an order.
import {useState} from 'react';
import Loading from '@/components/ui/Loading';
import {Chip, DataTable} from '@/components/ui';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {kpiMoney} from '@/lib/ui-core/money.js';
import {useAccountChoice, withAccount} from '@/lib/account-choice';
import {DASH, tone} from './trades-words';
import styles from './Trades.module.css';

export const SCENARIO_PATH = '/api/trades/personal/portfolio-risk/scenario';
export const SCENARIO_TITLE = 'What if';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const changeWords = v => (isNum(v) ? kpiMoney(v, {sign: true}) : DASH);
const worth = v => (isNum(v) ? kpiMoney(v) : DASH);
const FIELDS = [
  {key: 'move', limit: 'move_pct', label: 'Prices move (%)', step: 0.5},
  {key: 'iv', limit: 'iv_points', label: 'Volatility changes (points)', step: 1},
  {key: 'days', limit: 'days', label: 'Trading days pass', step: 1},
];
const NONE = {move: '0', iv: '0', days: '0'};

const COLUMNS = [
  {key: 'name', header: 'Position', label: 'Position', render: r => <b>{r.name}</b>},
  {key: 'now', header: 'Worth now', label: 'Worth now', align: 'end', render: r => worth(r.value_now)},
  {key: 'after', header: 'Worth then', label: 'Worth then', align: 'end', render: r => worth(r.value_after)},
  {key: 'change', header: 'Change', label: 'Change', align: 'end',
    render: r => <span data-tone={tone(r.change)}>{changeWords(r.change)}</span>},
];

/** The query string of the choices (a choice that is not a number stays out, so the read answers with its own refusal). */
export function scenarioQuery(choice) {
  return `move=${encodeURIComponent(choice.move)}&iv=${encodeURIComponent(choice.iv)}&days=${encodeURIComponent(choice.days)}`;
}

/** The answer in blocks (pure: Vitest renders it with a fixed answer). */
export function ScenarioAnswer({data}) {
  const unders = Array.isArray(data?.underlyings) ? data.underlyings : [];
  return <div data-testid="scenario-answer">
    <p><Chip tone="info">Simulated</Chip> {data.label}</p>
    {(data.lines || []).map((l, i) => <p key={i} data-testid="scenario-line">{l.text}</p>)}
    {unders.map(u => <section key={u.underlying} data-testid="scenario-underlying">
      <h4 className={styles.subHead}>{u.underlying}{isNum(u.spot) && isNum(u.spot_after) ? ` · ${worth(u.spot)} to ${worth(u.spot_after)}` : ''}</h4>
      {u.state === 'ok'
        ? <DataTable columns={COLUMNS} rows={u.legs} rowKey={r => r.name} label={`${u.underlying}: positions now and then`} />
        : <p className={styles.dim} data-testid="scenario-unavailable">Not simulated: {u.reason}</p>}
    </section>)}
    {(data.unreadable_legs || []).map(u => <p key={u.name} className={styles.dim}>{u.name}: not simulated ({u.reason})</p>)}
    <details className={styles.noteShots}>
      <summary>What this leaves out</summary>
      <ul>{(data.ignores || []).map((t, i) => <li key={i}>{t}</li>)}<li>{data.pricer}</li></ul>
    </details>
  </div>;
}

/** The card's body over the form state and the answer (the card wires them to the service). */
export function ScenarioBody({draft, onDraft, onShow, limits = null, data = null, loading = false, error = ''}) {
  const bounds = limits || data?.inputs?.limits || null;
  return <div data-testid="scenario-card">
    <form className={styles.noteForm} onSubmit={e => { e.preventDefault(); onShow(); }}>
      {FIELDS.map(f => {
        const [lo, hi] = bounds?.[f.limit] || [undefined, undefined];
        return <label key={f.key}>{f.label}{' '}
          <input type="number" inputMode="decimal" step={f.step} min={lo} max={hi} value={draft[f.key]} aria-label={f.label}
            onChange={e => onDraft({...draft, [f.key]: e.target.value})} />
        </label>;
      })}
      <button type="submit" className={styles.pill} disabled={loading}>Show what changes</button>
    </form>
    {error ? <p className="ui-state" data-tone="act" data-testid="scenario-unreadable">Could not simulate: {error}</p> : null}
    {loading ? <Loading label="Working it out…" lines={1} /> : null}
    {data && !error ? <ScenarioAnswer data={data} /> : null}
    {!data && !error && !loading
      ? <p className={styles.dim} data-testid="scenario-empty">Choose how far prices move, how much volatility changes and how many trading days pass, then press the button. Nothing is ordered.</p> : null}
  </div>;
}

/** The card: nothing is asked until you press the button. */
export default function ScenarioCard() {
  const [account] = useAccountChoice();
  const [draft, setDraft] = useState(NONE);
  const [asked, setAsked] = useState(null);
  const q = useQuery({queryKey: ['trades', 'scenario', account, asked], enabled: asked !== null, retry: false,
    refetchOnWindowFocus: false, staleTime: 30_000,
    queryFn: () => getJson(`${trackerBaseUrl()}${withAccount(`${SCENARIO_PATH}?${scenarioQuery(asked)}`, account)}`)});
  return <ScenarioBody draft={draft} onDraft={setDraft} onShow={() => setAsked({...draft})} data={asked ? q.data ?? null : null}
    loading={asked !== null && q.isFetching && !q.data} error={q.error ? q.error.message || 'no answer' : ''} />;
}
