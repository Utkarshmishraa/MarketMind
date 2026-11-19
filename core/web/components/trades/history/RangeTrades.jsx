'use client';
// Owner 11 Nov 2026 (restored from the old Trades History: the From / To range, "Earlier · range" with its net, and the
// range's execution pattern line): your closed trades of any span, older than the 30 days Today lists too. ONE read for
// the chosen span (GET /api/trades/personal/closed?from=&to=&account=, the trades service's whole legs, its execution
// summary and, T-3419, each Kite account's own range summary), only while History shows; picking a trade opens its file
// here (the closed trade file, its own read). T-3419 (owner 12 Nov 23:40 "Trades in a range - ui not proper"): each row
// is a two-line button (name and net whole on top; when, and the account under Both, below) in a list that scrolls
// inside the card; the sums are the server's (never added here). Read-only: nothing here places, modifies or cancels an order.
import Loading from '@/components/ui/Loading';
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import ReadError from '@/components/ui/ReadError';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {lastGoodText} from '@/lib/read-failure';
import {DEFAULT_ACCOUNT, withAccount} from '@/lib/account-choice';
import {executionPattern} from '../execution';
import FactTiles from '@/components/ui/FactTiles';
import {ClosedFile} from '../TradeFile';
import {amount, shortContract, tone, whenText} from '../trades-words';
import styles from './History.module.css';
import {Chip} from '@/components/ui';
import DayInput from '@/components/ui/DayInput';

export const RANGE_PATH = (from, to, account = DEFAULT_ACCOUNT) =>
  withAccount(`/api/trades/personal/closed?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`, account);
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The IST calendar day of `ms` and `days` before it, as YYYY-MM-DD (the default span: the last 90 days). */
export function defaultRange(ms, days = 90) {
  const ist = d => new Date(d + 5.5 * 3_600_000).toISOString().slice(0, 10);
  return {from: ist(ms - days * 86_400_000), to: ist(ms)};
}

/** The range's rows newest first, as the list shows them, and the server's own summary per account (count, won, lost,
 *  net after charges, without a net yet): under Both one per account, never one mixed total. */
export function rangeView(body) {
  const items = (Array.isArray(body?.items) ? body.items : []).slice().sort((a, b) => String(b.exit_at || '').localeCompare(String(a.exit_at || '')));
  const netOf = i => (typeof i.net_since_entry === 'number' ? i.net_since_entry : typeof i.net_pnl === 'number' ? i.net_pnl : null);
  const summaries = Array.isArray(body?.accounts) ? body.accounts : [];
  const named = summaries.length > 1;   // Both: every row names its account
  const rows = items.map(i => {
    const net = netOf(i);
    return {id: String(i.id), rev: i.rev, name: i.name || i.tradingsymbol, symbol: i.tradingsymbol, exchange: i.exchange,
      underlying: i.underlying, net, exit_at: i.exit_at, account: named ? i.account || null : null,
      word: net === null ? 'not known' : net > 0 ? 'won' : net < 0 ? 'lost' : 'flat'};
  });
  return {rows, summaries, named, pattern: executionPattern(body?.execution_summary)};
}

const count = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

function Summary({s, named}) {
  return <p className={styles.rangeSum} data-testid="range-summary" data-account={s.account?.letter}>
    {named ? <Chip>{s.account?.label}</Chip> : null}
    <b data-tone={tone(s.net)}>{amount(s.net)}</b>
    <span>{count(s.trades ?? 0, 'trade')} · {s.won ?? 0} won · {s.lost ?? 0} lost{s.unknown ? ` · ${s.unknown} without a net yet` : ''}</span>
  </p>;
}

export default function RangeTrades({now = Date.now(), account = DEFAULT_ACCOUNT}) {
  const [range, setRange] = useState(() => defaultRange(now));
  const [picked, setPicked] = useState(null);
  const valid = DAY.test(range.from) && DAY.test(range.to) && range.from <= range.to;
  const q = useQuery({queryKey: ['trades', 'range', range.from, range.to, account], enabled: valid, retry: false, refetchOnWindowFocus: false,
    staleTime: 60_000, queryFn: () => getJson(`${trackerBaseUrl()}${RANGE_PATH(range.from, range.to, account)}`)});
  const v = q.data ? rangeView(q.data) : null;
  const sel = v?.rows.find(r => r.id === picked) || null;
  return <div data-testid="trades-range">
    <p className={styles.dim}>
      <DayInput label="From" value={range.from} max={range.to} onChange={v => setRange(r => ({...r, from: v}))} />{' '}
      <DayInput label="To" value={range.to} min={range.from} onChange={v => setRange(r => ({...r, to: v}))} />
    </p>
    {!valid ? <p className={styles.warn}>Pick a From day on or before the To day.</p>
      : q.error ? <ReadError what="your trades in this range" lastGood={lastGoodText(q.dataUpdatedAt)} onRetry={() => q.refetch()} />
        : !v ? <Loading label="Reading this range…" lines={1} /> : <>
          {v.summaries.map(s => <Summary key={s.account?.id || 'one'} s={s} named={v.named} />)}
          {v.pattern ? (v.pattern.tiles.length ? <div data-testid="exec-patterns" title={v.pattern.title || undefined}>
            <FactTiles tiles={v.pattern.tiles} label="Exits in this range" /></div>
            : <p className={styles.dim} data-testid="exec-patterns">{v.pattern.text}</p>) : null}
          {sel ? <div data-testid="range-file"><ClosedFile row={sel} now={now} /></div> : null}
          {v.rows.length ? <ul className={styles.rangeList} data-testid="range-rows" aria-label="Trades in this range">{v.rows.map(r => <li key={r.id}>
            <button type="button" className={styles.rangeRow} aria-pressed={picked === r.id} data-word={r.word} onClick={() => setPicked(p => (p === r.id ? null : r.id))}>
              <strong title={r.name}>{shortContract(r.name)}</strong> <span className={styles.rangeMoney} data-tone={tone(r.net)}>{amount(r.net)}</span>
              <span className={styles.rangeWhen}>{whenText(r.exit_at, now)}{r.account?.label ? ` · ${r.account.label}` : ''}</span></button>
          </li>)}</ul> : <p className={styles.dim}>No trades closed in this range. A day with no rows had no trades recorded; it is not a zero result.</p>}
        </>}
  </div>;
}
