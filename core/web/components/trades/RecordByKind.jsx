'use client';
// T-3760: the "Your record by kind" card on Trades > History. Every figure is the trades service's
// (core/trades/record_by_kind.py, GET /api/trades/personal/record): your own closed trades grouped by kind (index or
// stock, call / put / future / shares, bought or sold) and, folded under each kind, by entry time, days to expiry and
// hold length; net after charges in rupees. A kind under the reporting minimum shows counts and rupees only and says
// "not enough trades yet to read a rate"; from the minimum on the win rate carries its interval. Each Kite account is
// its own table (A, B or Both, the page's one account choice). Your own record, not advice and not a prediction: this
// card says the figures and decides nothing.
import Loading from '@/components/ui/Loading';
import {DataTable} from '@/components/ui';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {istDateTime} from '@/lib/ist-format';
import {percentOf} from '@/lib/ui-core/money.js';
import {useAccountChoice, withAccount} from '@/lib/account-choice';
import {DASH, amount, tone} from './trades-words';
import styles from './Trades.module.css';

export const RECORD_PATH = '/api/trades/personal/record';
export const RECORD_TITLE = 'Your record by kind';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const hold = m => (!isNum(m) ? DASH : m < 60 ? `${Math.round(m)} min` : `${Math.floor(m / 60)} h ${Math.round(m % 60)} min`);
const BY_WORDS = {entry: 'Entry time', expiry: 'Days to expiry', hold: 'Hold'};

/** The win rate in words: with its interval from the minimum on, else why there is none. */
export function rateWords(row) {
  if (!row?.enough || !isNum(row.win_rate)) return 'not enough trades yet to read a rate';
  const iv = Array.isArray(row.win_rate_interval) ? ` (likely ${percentOf(row.win_rate_interval[0])} to ${percentOf(row.win_rate_interval[1])})` : '';
  return `${percentOf(row.win_rate)} won${iv}`;
}

function averageWords(row) {
  const iv = row?.enough && Array.isArray(row.avg_net_interval)
    ? ` (likely ${amount(row.avg_net_interval[0])} to ${amount(row.avg_net_interval[1])})` : '';
  return <span data-tone={tone(row.avg_net)}>{amount(row.avg_net)}{iv}</span>;
}

const COLUMNS = [
  {key: 'kind', header: 'Kind', label: 'Kind', render: r => <b>{r.words}</b>},
  {key: 'trades', header: 'Trades', label: 'Trades', align: 'end', render: r => `${r.trades} · ${r.wins} won · ${r.losses} lost`},
  {key: 'net', header: 'Net after charges', label: 'Net after charges', align: 'end',
    render: r => <span className={styles.num} data-tone={tone(r.net_total)}>{amount(r.net_total)}</span>},
  {key: 'avg', header: 'Average', label: 'Average', align: 'end', render: averageWords},
  {key: 'rate', header: 'Won', label: 'Won', render: r => <span data-testid="record-rate">{rateWords(r)}</span>},
  {key: 'median', header: 'Median', label: 'Median', align: 'end', render: r => amount(r.median_net)},
  {key: 'hold', header: 'Average hold', label: 'Average hold', align: 'end', render: r => hold(r.avg_hold_min)},
  {key: 'worst', header: 'Worst loss', label: 'Worst loss', align: 'end', render: r => amount(r.worst_loss)},
  {key: 'unknown', header: 'Net not known yet', label: 'Net not known yet', align: 'end', render: r => r.unknown_net || 0},
];
const FACE = ['kind', 'trades', 'net', 'avg', 'rate'];

function PartTables({row}) {
  const by = Object.keys(BY_WORDS).map(k => [k, (row.parts || []).filter(p => p.by === k)]).filter(([, rows]) => rows.length);
  if (!by.length) return null;
  return <details className={styles.noteShots} data-testid="record-parts">
    <summary>{row.words}: by entry time, days to expiry and hold</summary>
    {by.map(([k, rows]) => <section key={k}>
      <h4 className={styles.subHead}>{BY_WORDS[k]}</h4>
      <DataTable columns={COLUMNS} rows={rows} rowKey={r => r.kind} label={`${row.words} by ${BY_WORDS[k].toLowerCase()}`} face={FACE} />
    </section>)}
  </details>;
}

function OneAccount({block, named}) {
  const rows = block.rows || [];
  return <section data-testid="record-account" data-account={block.account?.letter}>
    {named ? <h4 className={styles.subHead}>{block.account?.label}</h4> : null}
    {block.trades ? <>
      <DataTable columns={COLUMNS} rows={rows} rowKey={r => r.kind || 'all'} label="Your closed trades by kind" face={FACE} />
      {rows.filter(r => r.kind).map(r => <PartTables key={r.kind} row={r} />)}
    </> : <p className="ui-state" data-testid="record-empty">No closed trade recorded yet{named ? ' in this account' : ''}.</p>}
  </section>;
}

/** The card's body over one answer of the read (pure: Vitest renders it with a fixed answer). */
export function RecordByKindBody({data, error = ''}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="record-unreadable">Your record could not be read: {error}</p>;
  if (!data) return <Loading label="Reading your record…" lines={1} />;
  const blocks = Array.isArray(data.accounts) ? data.accounts : [];
  return <div data-testid="record-by-kind">
    <p className={styles.dim}>{data.label} As of {istDateTime(data.as_of) || DASH}.</p>
    {blocks.map(b => <OneAccount key={b.account?.id} block={b} named={blocks.length > 1} />)}
    <p className={styles.dim}><small>{data.help}</small></p>
  </div>;
}

/** The record of the viewer's account choice (A, B or Both); it changes only when a trade closes. */
export function useRecordByKind() {
  const [account] = useAccountChoice();
  return useQuery({queryKey: ['trades', 'record-by-kind', account], retry: false, refetchOnWindowFocus: false,
    staleTime: 60_000, queryFn: () => getJson(`${trackerBaseUrl()}${withAccount(RECORD_PATH, account)}`)});
}

/** The card. */
export default function RecordByKind() {
  const q = useRecordByKind();
  return <RecordByKindBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} />;
}
