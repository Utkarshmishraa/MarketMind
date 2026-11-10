'use client';
// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk. ONE read (DESK_VIEW_PATH): the ideas service builds the
// whole first view when its data changes and serves it from memory; the event stream's desk_view_changed re-reads it at
// once (lib/use-live-query: push first, a safety poll otherwise). Ranked act now / watch / info in the shared left menu;
// the selected row's numbers beside it. A part the server could not build says so with its reason, never an empty list.
// Owner 9 Nov 2026 ("refactor, not change"): a selected idea opens its case cards again (./case/IdeaCase.jsx, the idea's
// one prepared read), with the old Desk's keys, help sheet and tour (./case/DeskKeys.jsx).
// Decision support only: nothing here orders, approves or records anything.
import {useEffect, useMemo, useRef, useState} from 'react';
import {caseRevealDelta} from '@/lib/case-reveal';
import PageLayout from '@/components/ui/PageLayout';
import ReadError from '@/components/ui/ReadError';
import {useNow} from '@/components/ui/use-now';
import {useLiveQuery} from '@/lib/use-live-query';
import {getJson} from '@/lib/get-json';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {lastGoodText} from '@/lib/read-failure';
import {ALERT_FOCUS_EVENT, focusFromSearch} from '@/components/alerts-global/alert-count';
import {useDrawer} from '@/components/ui/Drawer';
import {useShellSession} from '@/lib/shell-session';
import IdeaCase from './case/IdeaCase';
import {DeskHelp, DeskTour, TourChip, caseCardTitles, useDeskKeys, useDeskTour} from './case/DeskKeys';
import {eventIdOf} from './case/case-model';
import DeskRows from './DeskRows';
import {DESK_VIEW_KEY, DESK_VIEW_PATH, DESK_VIEW_POLL_MS, TRADES_HREF, ageText, defaultRow, deskSections, focusRow, indexLine, kpiLine, partLines, stopLine,
  toneOf} from './desk-view-model';
import styles from './DeskView.module.css';

/** The Desk view read (one cache entry; the data hub shares it between tabs and re-reads it on its change event). */
export function useDeskViewRead() {
  const url = `${orchestratorBaseUrl()}${DESK_VIEW_PATH}`;
  const read = useLiveQuery({key: DESK_VIEW_KEY, url, intervalMs: DESK_VIEW_POLL_MS});
  // Retry asks the service now (a kept failed answer is not re-served), then the query takes that answer
  const retry = async () => { await getJson(url).catch(() => null); return read.refetch(); };
  return {...read, retry};
}

function useFocus(body, onSelect) {
  const [focus, setFocus] = useState(null);
  useEffect(() => {
    setFocus(focusFromSearch(window.location.search));
    const on = ev => setFocus(String(ev?.detail?.id || 'latest'));
    window.addEventListener(ALERT_FOCUS_EVENT, on);
    return () => window.removeEventListener(ALERT_FOCUS_EVENT, on);
  }, []);
  useEffect(() => {
    if (!focus || !body) return;
    const hit = focusRow(body, focus);
    if (hit && hit.group === 'position') { window.location.assign(hit.href || TRADES_HREF); return; }   // your trade's one home
    if (hit) {
      onSelect(hit.key);
      document.querySelector(`[data-testid="desk-row"][data-key="${CSS.escape(hit.key)}"]`)?.scrollIntoView({block: 'nearest'});
    }
    setFocus(null);
  }, [focus, body, onSelect]);
}

export function DeskCase({row, now}) {
  if (!row) return <p className={styles.dim} data-testid="desk-case-empty">Select a row</p>;
  const age = ageText(row.at, now);
  return <section className={styles.case} data-testid="desk-case" data-key={row.key} aria-label={row.label}>
    <h2 className={styles.caseHead}>{row.label} <span className="ui-chip" data-tone={toneOf(row.status) === 'warn' ? 'act' : toneOf(row.status)}>{row.status}</span></h2>
    {row.numbers?.length ? <dl className={styles.facts}>
      {row.numbers.map(n => <div key={n.name}><dt>{n.name}</dt><dd className="num">{n.value}</dd></div>)}
    </dl> : null}
    {age ? <p className={styles.dim}>{`${age} ago`}</p> : null}
    {row.why ? <p className={styles.why}>{row.why}</p> : null}
    {row.href ? <a className="ui-btn" href={row.href}>Open on Trades ›</a> : null}
  </section>;
}

/** The tour's phase from the shell's session answer: 'live' (pre-open or in session: the tour waits), 'closed',
 *  'unknown' (not verified), or null (not read yet). */
export function tourPhase(session) {
  const mode = session && typeof session.mode === 'string' ? session.mode : null;
  if (!mode) return null;
  if (mode === 'UNKNOWN' || session.calendar_verified === false) return 'unknown';
  if (mode === 'HOLIDAY' || mode === 'CLOSED' || session.trading_day === false) return 'closed';
  return 'live';
}

const clickIn = sel => { const b = document.querySelector(sel); if (b) b.click(); return Boolean(b); };

function useDeskTools(sections, rows, selected, setSelected) {
  const drawer = useDrawer();
  const tour = useDeskTour(tourPhase(useShellSession()));
  const openHelp = () => drawer.open({id: 'desk-help', title: 'Desk help', body: <DeskHelp onTour={tour.start} cardTitles={caseCardTitles()} />});
  useDeskKeys({sections, rows, selected, select: setSelected, openHelp,
    openChart: () => clickIn('[data-testid="case-chart"]'), copy: () => clickIn('[data-testid="idea-case-head"] [data-copy-state]')});
  return <span className={styles.tools}>
    <TourChip tour={tour} />
    <button type="button" className="ui-btn" data-testid="desk-help-open" aria-label="Desk help: keys, tour and glossary" onClick={openHelp}>?</button>
    <DeskTour tour={tour} />
  </span>;
}

export function DeskScreen({body, error = '', updatedAt = null, onRetry = null, now = null}) {
  const [selected, setSelected] = useState(null);
  const sections = useMemo(() => deskSections(body), [body]);
  useFocus(body, setSelected);
  const rows = sections.flatMap(s => s.rows);
  const row = rows.find(r => r.key === selected) || defaultRow(sections);   // the old Desk: the first idea opens by itself
  const tools = useDeskTools(sections, rows, row?.key ?? null, setSelected);
  const eventId = eventIdOf(row);
  const rootRef = useRef(null);
  useEffect(() => {
    // T-2419: a row picked below the fold reveals its case; beside the list the case column is sticky and already in
    // view, so only the shell's page scroller moves, and only when the case head is out of view (one-column widths)
    const surface = rootRef.current?.closest('#shell-content');
    const head = rootRef.current?.querySelector('[data-testid="desk-case"]');
    if (selected && surface && head) surface.scrollTop += caseRevealDelta(surface.getBoundingClientRect(), head.getBoundingClientRect());
  }, [selected]);
  const lines = partLines(body), stop = stopLine(body);
  const head = <div className={styles.head}>
    {error && body ? <p className={styles.warn} role="status" data-testid="desk-read-stale">{`Could not read the Desk just now; these rows are the last view read. ${lastGoodText(updatedAt)}`}</p> : null}
    {lines.map(l => <p key={l.key} className={styles.warn} role="alert" data-testid="desk-part-error">{l.text}</p>)}
    {body?.day?.text ? <p className={styles.dim} data-testid="desk-day">{body.day.text}</p> : null}
    {stop ? <a className={styles.stopLine} href={stop.href} data-testid="desk-stop-line">{stop.text} · {stop.link} ›</a> : null}
    {tools}
  </div>;
  const list = !body ? (error ? <div data-testid="desk-read-error"><ReadError what="the Desk" lastGood={lastGoodText(updatedAt)} onRetry={onRetry} /></div>
    : <p role="status" data-testid="desk-loading">Reading the Desk…</p>)
    : <DeskRows sections={sections} now={now} selected={row?.key ?? null} onSelect={setSelected} head={head} />;
  // round 2 (owner 8 Nov: more information, less text): one KPI line and one index line, numbers only, as served
  const kpis = kpiLine(body), index = indexLine(body);
  return <div ref={rootRef} className={styles.root} data-testid="desk-view" data-version={body?.version || ''}>
    {kpis.length || index.length ? <div className={styles.top} data-testid="desk-top">
      {kpis.length ? <p className={styles.kpis} data-testid="desk-kpis">{kpis.map((k, i) => <span key={k.key} data-kpi={k.key}>{i ? ' · ' : ''}{k.text}</span>)}</p> : null}
      {index.length ? <p className={styles.index} data-testid="desk-index">{index.map((x, i) => <span key={x.key} data-direction={x.direction || undefined}>{i ? ' | ' : ''}{x.text}</span>)}</p> : null}
    </div> : null}
    <PageLayout label="Desk" list={list}>
      <DeskCase row={row} now={now} />
      {eventId ? <IdeaCase key={eventId} eventId={eventId} viewVersion={body?.version || ''} now={now} /> : null}
    </PageLayout>
  </div>;
}

export default function DeskView() {
  const read = useDeskViewRead();
  const now = useNow();
  return <DeskScreen body={read.data} error={read.error} updatedAt={read.updatedAt} onRetry={read.retry} now={now} />;
}
