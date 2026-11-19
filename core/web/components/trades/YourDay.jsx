'use client';
// T-3769 slice: the "Your day" card on Trades > Today. Every figure is the trades service's (core/trades/day_score.py,
// GET /api/trades/personal/day-score): from the midday time, in session, the midday check-in (your open book, what
// changed since the open, one line from your own record); after the close, the post-market review: each closed trade
// against the plan MarketMind showed when you entered it (R, and whether it left past its stop, before its stop or
// first target, or at a target), the alerts it showed, the net after charges, and the day in counts, not a grade.
// Advice only: nothing here blocks, limits or orders anything. An unknown is said as unknown, never 0.
import Loading from '@/components/ui/Loading';
import {DataTable} from '@/components/ui';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {sessionPeriod} from '@/lib/poll-cadence';
import {useAccountChoice, withAccount} from '@/lib/account-choice';
import {DASH, amount, rMult, tone} from './trades-words';
import styles from './Trades.module.css';

export const DAY_SCORE_PATH = '/api/trades/personal/day-score';
export const YOUR_DAY_TITLE = 'Your day';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const alertsWords = r => (isNum(r.alerts_shown) ? `${r.alerts_shown} shown, ${r.alerts_sounded} sounded` : DASH);

const COLUMNS = [
  {key: 'name', header: 'Trade', label: 'Trade', render: r => <b>{r.name}</b>},
  {key: 'left', header: 'Against its plan', label: 'Against its plan', render: r => r.words},
  {key: 'r', header: 'R', label: 'R', align: 'end', render: r => rMult(r.r_multiple)},
  {key: 'net', header: 'Net after charges', label: 'Net after charges', align: 'end',
    render: r => <span className={styles.num} data-tone={tone(r.net)}>{amount(r.net)}</span>},
  {key: 'alerts', header: 'Alerts', label: 'Alerts', render: alertsWords},
];

const Lines = ({lines, testId}) => (lines || []).map((l, i) => <p key={i} data-testid={testId} data-tone={l.rank === 'watch' ? 'watch' : undefined}>{l.text}</p>);
const Unavailable = ({parts}) => (parts || []).map(u => <p key={u.part} className={styles.dim}><small>{u.reason}</small></p>);

function Midday({block}) {
  return <section data-testid="day-midday">
    <h4 className={styles.subHead}>Midday check-in</h4>
    <Lines lines={block.lines} testId="day-line" />
    <Unavailable parts={block.unavailable} />
  </section>;
}

function PostMarket({block}) {
  return <section data-testid="day-post">
    <h4 className={styles.subHead}>After the close</h4>
    <Lines lines={block.lines} testId="day-line" />
    {block.trades?.length ? <DataTable columns={COLUMNS} rows={block.trades} rowKey={r => String(r.id)} label="Your closed trades against their plans" /> : null}
    <Unavailable parts={block.unavailable} />
  </section>;
}

/** The card's body over one answer of the read (pure: Vitest renders it with a fixed answer). */
export function YourDayBody({data, error = ''}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="day-unreadable">Your day could not be read: {error}</p>;
  if (!data) return <Loading label="Reading your day…" lines={1} />;
  const blocks = Array.isArray(data.accounts) ? data.accounts : [];
  if (data.state === 'NOT_A_SESSION') return <p className="ui-state" data-testid="day-no-session">Not a trading session: {data.state_reason || 'no day to score'}.</p>;
  if (data.state === 'BEFORE_MIDDAY') return <p className={styles.dim} data-testid="day-waiting">Your day is scored from the midday check-in: {data.state_reason || 'later today'}.</p>;
  return <div data-testid="your-day">
    <p className={styles.dim}>{data.label}</p>
    {blocks.map(b => <div key={b.account?.id} data-testid="day-account">
      {blocks.length > 1 ? <h4 className={styles.subHead}>{b.account?.label}</h4> : null}
      {b.midday ? <Midday block={b.midday} /> : null}
      {b.post_market ? <PostMarket block={b.post_market} /> : null}
    </div>)}
  </div>;
}

/** The read of the viewer's account choice (A, B or Both): in session it is read every few minutes, off-market rarely. */
export function useYourDay() {
  const [account] = useAccountChoice();
  return useQuery({queryKey: ['trades', 'day-score', account], retry: false, refetchOnWindowFocus: false,
    refetchInterval: () => sessionPeriod(300_000), queryFn: () => getJson(`${trackerBaseUrl()}${withAccount(DAY_SCORE_PATH, account)}`)});
}

/** The card. */
export default function YourDay() {
  const q = useYourDay();
  return <YourDayBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} />;
}
