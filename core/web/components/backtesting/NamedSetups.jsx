'use client';
// T-3125 (owner 6 Nov 2026: "these are all strategies right, can we place them in their respective places so we can visit on ui and
// see its result by running again and again with different parameters"): the named setups from one list (core/config/my_strategies.yaml)
// and their saved report and tuning notes (backtest.setup_runs.named_setups, no recompute). The status word is the one proof
// rule's, from the server; the page never decides it. Owner only, like Test a setup.
// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): ONE card on Research › Test, one table row per setup
// (live on alerts first); a name opens its whole record (evidence, figures, status, last rerun, tuning) and its "Tune or
// rerun" in the drawer; the card's long summary is in the card's own detail. Served sentences read in plain words.
import Loading from '@/components/ui/Loading';
import {useQuery} from '@tanstack/react-query';
import {Chip, useDrawer} from '@/components/ui';
import {getJson} from '@/lib/get-json';
import {deskApi} from '@/lib/desk-shared';
import {plainText} from '@/lib/plain-words';
import {valueFreshness} from '@/lib/data-freshness.js';
import {istDateWeekday} from '@/lib/ist-format';

// UI spec RT6 (16 Nov: "Saved reports · refreshed 2026-11-07", 9 days old, no stale mark): the day in words ("Sat 7 Nov")
// and the shared freshness chip (lib/data-freshness.js valueFreshness: off-market "Closed · as of close", in session
// STALE once older than a day and a half)
const SAVED_STALE_S = 36 * 3600;
export function savedChip(refreshed, session, now = Date.now()) {
  if (!refreshed) return '';
  const asOf = /^\d{4}-\d{2}-\d{2}$/.test(String(refreshed)) ? `${refreshed}T12:00:00+05:30` : refreshed;
  return valueFreshness({session, value: refreshed, asOf, now, staleAfterS: SAVED_STALE_S}).chip;
}
const dayWords = d => (/^\d{4}-\d{2}-\d{2}/.test(String(d || '')) ? istDateWeekday(/T/.test(d) ? d : `${d}T12:00:00+05:30`) : '') || d;
import {countText, figureText, rText, rangeText, toneOf} from './setup-test';
import {tuneHref} from './backtest-routes';
import {LAYOUT} from '@/lib/ui-layout.js';

/** The rows on the card face (layout.json lists.groupRows); the rest open under the card's "more". */
export const NAMED_FACE = LAYOUT.lists.groupRows;
import own from './SetupTest.module.css';
import table from './BacktestScreens.module.css';

const LONG_READ = 20000;
export const NAMED_HELP = 'Each setup on your list with its saved backtest report and what tuning tried; a name opens its record and the way to rerun it here.';
export const NAMED_COLUMNS = Object.freeze(['Setup', 'Alerts', 'Result', 'Sample, trades', 'Status']);

function Words({title, rows}) {
  if (!(rows || []).length) return null;
  return <><p className={own.heading}>{title}</p><ul className={own.list}>{rows.map(text => <li key={text}><span className={own.sub}>{plainText(text)}</span></li>)}</ul></>;
}

/** One named setup's record: result, sample, status, the way to rerun it, then what tuning found. */
export function NamedCard({card}) {
  const tuning = card.tuning || {};
  const tries = card.tries || {};
  const facts = [
    ...(card.result ? [{key: 'result', label: 'Result', value: rText(card.result.net_r), tone: toneOf(card.result.net_r)}, {key: 'range', label: 'Likely average', value: rangeText(card.result.ci)}] : []),
    ...(card.sample ? [{key: 'sample', label: 'Sample, trades', value: countText(card.sample.trades)}] : []),
    {key: 'status', label: 'Status', value: card.status},
    ...(card.facts || []).filter(f => f.kind !== 'text').map(f => ({key: f.label, label: f.label, value: figureText(f.value, f.kind), tone: f.kind === 'r' || f.kind === 'rupees' ? toneOf(f.value) : undefined})),
  ];
  return <section data-testid="named-setup" data-setup={card.id} data-status={card.status}>
    {card.label ? <p className={own.strong} data-testid="named-label">{plainText(card.label)}</p> : null}
    <p className={own.say} data-testid="named-evidence">{plainText(card.evidence)}</p>
    <dl className={own.facts}>{facts.map(f => <div key={f.key}><dt>{f.label}</dt><dd data-tone={f.tone} data-testid={`named-${f.key}`}>{f.value}</dd></div>)}</dl>
    {card.result?.words ? <p className={own.say}>{card.result.words}. {card.sample?.words}.</p> : null}
    {(card.facts || []).filter(f => f.kind === 'text').map(f => <p className={own.say} key={f.label}><strong>{f.label}:</strong> {plainText(f.value)}.</p>)}
    <p className={own.say} data-testid="named-status-why">{card.status}: {plainText(card.status_why)}</p>
    {card.runs_on ? <p className={own.say}>{plainText(card.runs_on)}</p> : null}
    {card.last_run ? <p className={own.say} data-testid="named-last-run">Last rerun, {card.last_run.from} to {card.last_run.to}: {card.last_run.top_line}. {card.last_run.verdict}.</p> : <p className={own.say}>Not rerun here yet.</p>}
    <div className={own.row}><a className="ui-btn" data-testid="named-tune" href={tuneHref(card.id)}>Tune or rerun</a></div>
    <details className={own.group} data-testid="named-tuning"><summary>Tuning: {countText((tries.report || 0) + (tries.here || 0))} tries counted</summary>
      <Words title="What was tried" rows={tuning.tried} />
      <Words title="What helped" rows={tuning.helped} />
      <Words title="What did not" rows={tuning.did_not} />
      <p className={own.say} data-testid="named-tries">{countText(tries.report || 0)} in the report, {countText(tries.here || 0)} rerun here under this name. {plainText(tuning.tries_words)}</p>
    </details>
  </section>;
}

const aliveChip = live => <Chip tone={live ? 'act' : 'dec'}>{live ? 'Live on alerts' : 'Research'}</Chip>;

/** The setups as one table, live on alerts first; a name opens its record in the drawer. */
export function NamedTable({cards}) {
  const drawer = useDrawer();
  const rows = cards;
  return <div className={table.tableWrap}><table className={`${table.table} ${table.wide} ${table.stackTable}`} data-testid="named-table">
    <thead><tr>{NAMED_COLUMNS.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
    <tbody>{rows.map(card => <tr key={card.id} data-testid="named-row" data-setup={card.id} data-live={card.live ? 'yes' : 'no'}>
      <th scope="row" data-label={NAMED_COLUMNS[0]}><button type="button" className={table.open} data-testid="named-open" aria-haspopup="dialog"
        onClick={() => drawer.open({id: `named:${card.id}`, title: card.name, size: 'wide', state: aliveChip(card.live), body: <NamedCard card={card} />})}>{card.name}</button></th>
      <td data-label={NAMED_COLUMNS[1]}>{aliveChip(card.live)}</td>
      <td data-label={NAMED_COLUMNS[2]}><span className={table.fig} data-tone={card.result ? toneOf(card.result.net_r) : 'none'}>{card.result ? rText(card.result.net_r) : '—'}</span></td>
      <td data-label={NAMED_COLUMNS[3]}>{card.sample ? countText(card.sample.trades) : '—'}</td>
      <td data-label={NAMED_COLUMNS[4]}>{card.status}</td>
    </tr>)}</tbody>
  </table></div>;
}

/** The one Named setups card from one read ({data, error}). */
export function namedCard({data, error, session = null, now = Date.now()}) {
  const base = {id: 'named', title: 'Named setups', urgency: 'info', help: NAMED_HELP};
  if (error) return {...base, body: <p className={own.say} role="status" data-testid="named-refused">{error}</p>};
  if (!data) return {...base, body: <Loading label="Loading…" lines={1} />};
  // owner 16 Nov 2026 (cards grew long): the live setups first, the first rows on the face, the rest under "more"
  const cards = [...(data.cards || [])].sort((a, b) => Number(Boolean(b.live)) - Number(Boolean(a.live)));
  const live = cards.filter(c => c.live).length;
  return {...base, urgency: live ? 'watch' : 'info', count: cards.length, chip: <Chip tone={live ? 'act' : 'dec'}>{live ? `${live} live on alerts` : 'Research'}</Chip>,
    body: cards.length ? <NamedTable cards={cards.slice(0, NAMED_FACE)} /> : <p className={own.say} data-testid="named-none">No named setup yet: a setup added to your list shows here with its saved report.</p>,
    full: cards.length > NAMED_FACE ? <NamedTable cards={cards.slice(NAMED_FACE)} /> : undefined,
    detail: <section data-testid="named-summary">
      <p className={own.say} data-testid="named-live-line">{plainText(data.line)}</p>
      <p className={own.say}>{plainText(data.source)}. Refreshed {dayWords(data.refreshed)}. A figure here is the saved report's, never worked out again when you open this page.</p></section>,
    footer: [`Saved reports · ${data.refreshed ? dayWords(data.refreshed) : 'refresh day not known'}`, savedChip(data.refreshed, session, now)].filter(Boolean).join(' · ')};
}

export function useNamedSetupCard() {
  const q = useQuery({queryKey: ['setup-test-named'], retry: false, refetchOnWindowFocus: false, queryFn: () => getJson(`${deskApi()}/setup-test/named`, LONG_READ)});
  return namedCard({data: q.data ?? null, error: q.error ? q.error.message || 'unavailable' : ''});
}
