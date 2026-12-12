'use client';
// Owner 19 Nov 2026 (the first thing he will use): "whatever trade was suggested the entire day should be available post
// market on the Trades page, so we can check and analyse which worked and which failed, and the system can redo analysis,
// refine and tune". Trades > Day review: EVERY idea the system raised in a session (alerted, held back, missed, not offered
// with the reason), each with what happened afterwards on our recorded bars and a plain verdict; the strip, the filters
// and the CSV of the same table. The rows are the ideas service's one day table (core/ideas/day_table.py, GET
// /api/ideas/day-review/table): this view only draws them, nothing is computed here. PAPER / SIMULATED where it is a replay.
// Owner only (the Trades page shows anyone else one private line). Information only: no order is placed, ever.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {Chip, DataTable, PageLayout} from '@/components/ui';
import ReadError from '@/components/ui/ReadError';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {istClock, istDateWeekday} from '@/lib/ist-format';
import {familyName} from '@/lib/plain-words';
import {useTradesView} from '@/hooks/useTradesView';
import {useAccountChoice} from '@/lib/account-choice';
import {DASH, amount, price, shortContract, tone} from '../trades-words';
import styles from '../Trades.module.css';

export const TABLE_PATH = '/api/ideas/day-review/table';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const TONES = {WORKED: 'ok', STOPPED_OUT: 'crit', FAILED: 'crit', EXPIRED: 'info', NOT_TRADABLE: 'act', NOT_OFFERED: 'info', UNDECIDED: 'info'};

/** ?session=...&kind=...: only what is set. Pure. */
export function tableQuery({session, kind, rule, verdict} = {}) {
  const p = new URLSearchParams();
  Object.entries({session, kind, rule, verdict}).forEach(([k, v]) => { if (v) p.set(k, v); });
  const text = p.toString();
  return text ? `?${text}` : '';
}
export const tableUrl = (q, csv = false) => `${ideasBaseUrl()}${TABLE_PATH}${csv ? '.csv' : ''}${tableQuery(q)}`;

const shareText = v => (isNum(v) ? `${v.toFixed(0)}%` : DASH);
/** T-4273 (live review 20 Nov 2026: '100% worked, 0% failed' over 2 decided of 6 alerted): the share is of the decided ones, and the undecided are said beside it. */
const undecidedText = g => (isNum(g?.alerted) && isNum(g?.decided) && g.alerted > g.decided ? `; ${g.alerted - g.decided} alerted not decided yet` : '');
const ofDecided = g => (isNum(g.worked_pct) || isNum(g.failed_pct) ? ` of ${g.decided}` : '');
const lag = s => (!isNum(s) ? '' : s < 90 ? `${Math.round(s)} s later` : `${Math.round(s / 60)} min later`);

/** The strip's tiles from a table's summary: ideas, alerted, worked, failed, the average result. Pure. */
export function stripKpis(table) {
  const s = table?.summary;
  if (!s) return [];
  return [
    {id: 'ideas', label: 'Ideas raised', value: String(s.ideas), change: `${s.alerted} alerted`, help: 'Every idea the system raised that day: alerted, held back, missed or not offered.'},
    {id: 'worked', label: 'Worked', value: shareText(s.worked_pct), change: `of ${s.decided} alerted and decided${undecidedText(s)}`, help: 'Alerted ideas that reached target 1, as a share of the alerted ideas whose outcome is decided. Open ones are left out.'},
    {id: 'failed', label: 'Failed', value: shareText(s.failed_pct), change: 'stopped out or lost', help: 'Alerted ideas that were stopped out or ended at a loss, as a share of the alerted ideas whose outcome is decided.'},
    {id: 'average', label: 'Average result', value: isNum(s.average_result_rupees_1_lot) ? amount(s.average_result_rupees_1_lot) : null,
      reason: isNum(s.average_result_rupees_1_lot) ? undefined : 'No priced result yet', change: `one lot, after costs, over ${s.priced} priced`,
      help: 'Paper result of one lot at the card’s entry, stop and targets, after our costs. SIMULATED: it is not your account’s result.'},
  ];
}

/** The levels in one line: entry, stop in force, targets. */
export const levelsLine = r => [`entry ${price(r.entry)}`, `stop ${price(r.stop_in_force)}${r.stop_note && /\(/.test(r.stop_note) ? ` (${r.stop_note.replace(/^.*\(/, '').replace(/\)$/, '')})` : ''}`,
  ...['target_1', 'target_2', 'target_3'].filter(k => isNum(r[k])).map((k, i) => `T${i + 1} ${price(r[k])}`)].join(' · ');

/** What happened, in order of time: target times, the stop, the exit. */
export function happenedLine(r) {
  const at = (v, w) => (v ? `${w} ${istClock(v)}` : null);
  const parts = [at(r.target_1_at, 'target 1'), at(r.target_2_at, 'target 2'), at(r.target_3_at, 'target 3'), at(r.stop_at, 'stop touched'),
    r.exit_at ? `ended ${istClock(r.exit_at)}${r.exit_reason ? `: ${r.exit_reason}` : ''}` : (r.exit_reason || null)].filter(Boolean);
  const range = isNum(r.best_price) && isNum(r.worst_price) ? `best ${price(r.best_price)}, worst ${price(r.worst_price)} after entry` : null;
  return [...parts, range].filter(Boolean).join(' · ') || (r.alerted ? (r.verdict === 'UNDECIDED' ? 'Outcome not stored yet' : 'Not decided yet') : DASH);   // T-4272: one wording with the verdict chip
}

const COLUMNS = [
  {key: 'name', header: 'Idea', label: 'Idea', render: r => <><b data-testid="day-name">{shortContract(r.name)}</b> <small>{r.kind}</small>
    <div><small>{ruleLabel(r.rule)}</small></div></>},
  {key: 'when', header: 'Signal and alert', label: 'Signal and alert', render: r => <>{r.signal_at ? `signal ${istClock(r.signal_at)}` : DASH}
    <div><small>{r.alerted && r.alert_at ? `alerted ${istClock(r.alert_at)}${lag(r.alert_lag_seconds) ? `, ${lag(r.alert_lag_seconds)}` : ''}` : r.state}</small></div></>},
  {key: 'levels', header: 'Levels', label: 'Levels', render: r => (isNum(r.entry) || isNum(r.stop_in_force) ? levelsLine(r) : DASH)},
  {key: 'happened', header: 'What happened', label: 'What happened', render: r => <>{happenedLine(r)}{r.reason && r.reason !== r.state ? <div><small>{r.reason}</small></div> : null}</>},
  {key: 'result', header: 'Result per lot', label: 'Result per lot', align: 'end', sortValue: r => r.result_rupees_1_lot,
    render: r => (isNum(r.result_rupees_1_lot) ? <span className={styles.num} data-tone={tone(r.result_rupees_1_lot)}>{amount(r.result_rupees_1_lot)}
      <div><small>{r.result_basis}</small></div></span> : <span title="Not decided or not priced yet">{DASH}</span>)},
  {key: 'verdict', header: 'Verdict', label: 'Verdict', sortValue: r => r.verdict_words, render: r => <Chip tone={TONES[r.verdict] || 'info'} data-testid="day-verdict" data-verdict={r.verdict}>{r.verdict_words}</Chip>},
  {key: 'you', header: 'You', label: 'You', render: r => (r.taken ? 'you took it' : r.your_trade || DASH)},
];
const FACE = ['name', 'when', 'happened', 'result', 'verdict'];

/** The rows of the day as one table (pure: Vitest renders it with a fixed answer). */
export function DayTable({table}) {
  return <div data-testid="day-table">
    <DataTable columns={COLUMNS} rows={table.rows || []} rowKey={r => r.row_key} label="Every idea of the day" face={FACE}
      empty={<p className="ui-state" data-testid="day-empty">No idea was raised in this session.</p>} />
    <p className={styles.dim}><small>{table.label}</small></p>
  </div>;
}

/** Your own closed trades of the chosen day (the Trades view's closed list), each opening its trade file. Pure. */
export function yourTradesOf(view, session) {
  const rows = view?.parts?.closed?.state === 'ok' ? view.parts.closed.rows || [] : [];
  return rows.filter(r => r.day === session);
}

/** T-4309 item 4 (live 20 Nov: '14:06-09:29' read as exit before entry for a trade entered the day before): when the trade
 *  was entered on another day than it left, each time carries its weekday ('Wed 14:06 – Thu 09:29'). */
export function inOutTimes(entryAt, exitAt) {
  const from = istClock(entryAt), to = istClock(exitAt);
  const a = istDateWeekday(entryAt), b = istDateWeekday(exitAt);
  if (a && b && a !== b) return `${a.split(' ')[0]} ${from} – ${b.split(' ')[0]} ${to}`;
  return `${from}–${to}`;
}

export function YourTrades({rows}) {
  if (!rows.length) return <p className="ui-state" data-testid="day-no-trades">You closed no trade this day.</p>;
  const cols = [{key: 'name', header: 'Trade', label: 'Trade', render: r => <a href={`/trades?trade=${encodeURIComponent(r.id)}`} data-testid="day-your-trade"><b>{shortContract(r.name)}</b></a>},
    {key: 'inout', header: 'In and out', label: 'In and out', render: r => `${price(r.entry)} → ${price(r.exit)}${r.entry_at ? ` · ${inOutTimes(r.entry_at, r.exit_at)}` : ''}`},
    {key: 'net', header: 'Net after charges', label: 'Net after charges', align: 'end', render: r => <span className={styles.num} data-tone={tone(r.net)}>{amount(r.net)}</span>},
    {key: 'word', header: 'Result', label: 'Result', render: r => r.word}];
  return <DataTable columns={cols} rows={rows} rowKey={r => r.id} label="Your trades of the day" />;
}

/** T-4309 item 5 (live 20 Nov: 'Scenario - scenario s2a', 'My ema 9 20 30 breakout' in the Rule filter): a rule key shows the
 *  trader name of the lib/plain-words map (its part after the last ' - ' or ' · '); the key itself stays the filter value. */
export function ruleLabel(key) {
  const text = String(key ?? '');
  const at = Math.max(text.lastIndexOf(' - '), text.lastIndexOf(' · '));
  const head = at > 0 ? text.slice(0, at + 3) : '', tail = at > 0 ? text.slice(at + 3) : text;
  const named = familyName(tail);
  // T-4309 (live 10 Dec: 'F&O breakout/breakdown · Fno breakdown'): a tail that already says the group's words stands alone
  return named ? (named.startsWith('F&O ') && head.startsWith('F&O ') ? named : `${head}${named}`) : text;
}

function ByGroup({title, groups}) {
  const rows = Object.entries(groups || {}).map(([name, g]) => ({name, ...g}));
  if (!rows.length) return null;
  const cols = [{key: 'name', header: title, label: title, render: r => <b>{title === 'Rule' ? ruleLabel(r.name) : r.name}</b>},
    {key: 'ideas', header: 'Ideas', label: 'Ideas', align: 'end', render: r => `${r.ideas} · ${r.alerted} alerted`},
    {key: 'worked', header: 'Worked', label: 'Worked', align: 'end', render: r => `${shareText(r.worked_pct)}${ofDecided(r)}${undecidedText(r)}`},
    {key: 'failed', header: 'Failed', label: 'Failed', align: 'end', render: r => `${shareText(r.failed_pct)}${ofDecided(r)}`},
    {key: 'avg', header: 'Average', label: 'Average', align: 'end', render: r => (isNum(r.average_result_rupees_1_lot) ? amount(r.average_result_rupees_1_lot) : DASH)}];
  return <DataTable columns={cols} rows={rows} rowKey={r => r.name} label={`Ideas ${title.toLowerCase()}`} />;
}

export function useDayTable(query, enabled = true) {
  return useQuery({queryKey: ['ideas', 'day-table', query], enabled, retry: false, refetchOnWindowFocus: false, staleTime: 60_000,
    queryFn: () => getJson(tableUrl(query), 20000)});
}

/** The day's words: "Tue 6 Oct · the last session", with its stored state. */
const dayWords = t => (t?.session ? istDateWeekday(`${t.session}T12:00:00+05:30`) : '');

function Filters({table, value, onChange}) {
  const s = table?.summary || {};
  const select = (key, label, options) => <label className={styles.dim}>{label}{' '}
    <select value={value[key] || ''} onChange={e => onChange({...value, [key]: e.target.value || ''})} data-testid={`day-filter-${key}`}>
      <option value="">All</option>{options.map(([v, w]) => <option key={v} value={v}>{w}</option>)}</select></label>;
  return <p data-testid="day-filters">
    {select('kind', 'Kind', Object.keys(s.by_kind || {}).map(k => [k, k]))}{' '}
    {select('rule', 'Rule', Object.keys(s.by_rule || {}).map(k => [k, ruleLabel(k)]))}{' '}
    {select('verdict', 'Verdict', Object.entries(table?.verdicts || {}))}
  </p>;
}

/** The board over one answer (pure apart from its handlers). */
export function DayReviewBoard({table, shown, loading = false, error = '', filterError = '', onRetry = null, filters = {}, onFilters = () => {}, onSession = () => {}, csvHref = '', trades = []}) {
  const label = 'Trades · Day review';
  const t = shown || table;
  let body = null;
  if (!t && loading) body = <p className={styles.dim} data-testid="day-loading">Reading the day’s ideas…</p>;
  // the endless-loader fix (live 9 Dec: the ideas service answered 503): a failed read says so in plain words, with Retry
  else if (!t && error) body = <div role="alert" data-testid="day-unreadable"><ReadError what="the day’s ideas" lastGood="No successful read yet. The ideas service did not answer." onRetry={onRetry} /></div>;
  const cards = t ? [
    {id: 'day', title: `Every idea · ${dayWords(t)}`, w: 2, body: <>
      <p className={styles.dim} data-testid="day-nav">
        <button type="button" className="ui-btn" disabled={!t.previous_session} onClick={() => onSession(t.previous_session)} data-testid="day-prev">Earlier day</button>{' '}
        <button type="button" className="ui-btn" disabled={!t.later_session} onClick={() => onSession(t.later_session)} data-testid="day-next">Later day</button>{' '}
        <a className="ui-btn" href={csvHref} download data-testid="day-csv">Download the table (CSV)</a>
        {t.outcome_basis ? <small> · {t.outcome_basis}</small> : null}
      </p>
      {t.note ? <p className="ui-state" data-tone="act" data-testid="day-note">{t.note}</p> : null}
      <Filters table={table || t} value={filters} onChange={onFilters} />
      {filterError ? <p className="ui-state" data-tone="act" role="alert" data-testid="day-filter-unreadable">This filter could not be read, so the table below is not filtered. Pick it again in a moment.</p> : null}
      <DayTable table={t} />
    </>},
    {id: 'yours', title: 'Your trades this day', body: <YourTrades rows={trades} />},
    {id: 'by-kind', title: 'By kind', body: <ByGroup title="Kind" groups={t.summary?.by_kind} />},
    {id: 'by-rule', title: 'By rule', body: <ByGroup title="Rule" groups={t.summary?.by_rule} />},
  ] : undefined;
  return <main className={styles.scope} data-testid="day-review-page">
    <h1 className="ui-sr">{label}</h1>
    <PageLayout label={label} kpis={t ? stripKpis(t) : []} cards={cards}>{body}</PageLayout>
  </main>;
}

function useDayReviewData() {
  const [session, setSession] = useState('');
  const [filters, setFilters] = useState({});
  const active = Boolean(filters.kind || filters.rule || filters.verdict);
  const [account] = useAccountChoice();
  const mine = useTradesView(account).view;
  const all = useDayTable({session});
  const cut = useDayTable({session, ...filters}, active);
  const pick = next => { setSession(next || ''); setFilters({}); };
  return {table: all.data ?? null, shown: active ? cut.data ?? null : all.data ?? null, loading: all.isLoading,
    error: all.error ? all.error.message || 'no answer' : '', filterError: active && cut.error ? 'unreadable' : '',
    onRetry: () => all.refetch(), trades: yourTradesOf(mine, all.data?.session), filters, onFilters: setFilters, onSession: pick,
    csvHref: tableUrl({session: all.data?.session || session, ...filters}, true)};
}

/** The day review inside Trades > History. The idea table stays visible in the page's one card flow. */
export function DayReviewHistory() {
  const {table, shown, loading, error, filterError, onRetry, trades, filters, onFilters, onSession, csvHref} = useDayReviewData();
  const t = shown || table;
  if (!t && loading) return <p className={styles.dim} data-testid="day-loading">Reading the day’s ideas…</p>;
  if (!t && error) return <div role="alert" data-testid="day-unreadable"><ReadError what="the day’s ideas" lastGood="No successful read yet. The ideas service did not answer." onRetry={onRetry} /></div>;
  if (!t) return <p className={styles.dim}>No day review is available.</p>;
  return <div data-testid="day-review-history">
    <p className={styles.dim} data-testid="day-nav">
      <button type="button" className="ui-btn" disabled={!t.previous_session} onClick={() => onSession(t.previous_session)} data-testid="day-prev">Earlier day</button>{' '}
      <button type="button" className="ui-btn" disabled={!t.later_session} onClick={() => onSession(t.later_session)} data-testid="day-next">Later day</button>{' '}
      <a className="ui-btn" href={csvHref} download data-testid="day-csv">Download the table (CSV)</a>
      {t.outcome_basis ? <small> · {t.outcome_basis}</small> : null}
    </p>
    {t.note ? <p className="ui-state" data-tone="act" data-testid="day-note">{t.note}</p> : null}
    <Filters table={table || t} value={filters} onChange={onFilters} />
    {filterError ? <p className="ui-state" data-tone="act" role="alert" data-testid="day-filter-unreadable">This filter could not be read, so the table below is not filtered. Pick it again in a moment.</p> : null}
    <DayTable table={t} />
    <details data-testid="day-history-trades"><summary>Your trades this day</summary><YourTrades rows={trades} /></details>
    <details data-testid="day-history-groups"><summary>Results by kind and rule</summary>
      <ByGroup title="Kind" groups={t.summary?.by_kind} /><ByGroup title="Rule" groups={t.summary?.by_rule} />
    </details>
  </div>;
}
