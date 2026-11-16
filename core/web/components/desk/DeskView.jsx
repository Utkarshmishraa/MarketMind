'use client';
// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk. ONE read (DESK_VIEW_PATH): the ideas service builds the
// whole first view when its data changes and serves it from memory; the event stream's desk_view_changed re-reads it at
// once (lib/use-live-query: push first, a safety poll otherwise). Ranked act now / watch / info in the shared left menu;
// the selected row's numbers beside it. A part the server could not build says so with its reason, never an empty list.
// Owner 9 Nov 2026 ("refactor, not change"): a selected idea opens its case cards again (./case/IdeaCase.jsx, the idea's
// one prepared read), with the old Desk's keys, help sheet and tour (./case/DeskKeys.jsx).
// Owner 12 Nov 2026 (T-3402): nothing above the list's Act now band but the read's own state (no day lines, alert load,
// My strategy counts, links or open-trade line: the Desk shows ideas, not open trades), and every row's case says why it
// fired, the levels to watch and its chart (the row's served `case`, desk-view-model caseView).
// Decision support only: nothing here orders, approves or records anything.
import {useEffect, useMemo, useRef, useState} from 'react';
import {safeHttpUrl} from '@/lib/safe-url';
import {caseRevealDelta} from '@/lib/case-reveal';
import PageLayout from '@/components/ui/PageLayout';
import ReadError from '@/components/ui/ReadError';
import {useNow} from '@/components/ui/use-now';
import {useLiveQuery} from '@/lib/use-live-query';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {lastGoodText} from '@/lib/read-failure';
import {ALERT_FOCUS_EVENT, focusFromSearch} from '@/components/alerts-global/alert-count';
import {useDrawer} from '@/components/ui/Drawer';
import {useShellSession} from '@/lib/shell-session';
import IdeaCase from './case/IdeaCase';
import {DeskHelp, DeskTour, TourChip, caseCardTitles, useDeskKeys, useDeskTour} from './case/DeskKeys';
import {eventIdOf} from './case/case-model';
import DeskRows from './DeskRows';
import ReplaySlider from './ReplaySlider';
import TakeThis from './TakeThis';
import WaitingActions from './WaitingActions';
import {isTrustedAppHostname} from '@/lib/backend-transport';
import {ageText, caseView, newsView, dayBanner, defaultRow, deskMode, deskRead, deskSections, focusRow, kpiLine, myStrategyCount,
  needsYouCount, offMarketSections, onlyMine, partLines, replaySteps, rowsAt, scannerLine, toneOf, INDEX_CHOICES, INSTRUMENTS, SIDES, segmentSections,
  segmentButtonCounts, segmentCountWords, noSideWords} from './desk-view-model';
import {baseTitle, setPageTitle} from '@/components/alerts-global/tab-title';
import styles from './DeskView.module.css';

/** The Desk view read (one cache entry; the data hub shares it between tabs and re-reads it on its change event).
 *  T-3293: `mode` another day (a Test a day run, a session's review) reads that day's prepared view instead; null = the
 *  page address is not read yet (nothing is read). */
export function useDeskViewRead(mode = {kind: 'live'}, on = true) {
  const r = deskRead(mode || {kind: 'live'});
  const url = `${ideasBaseUrl()}${r.path}`;
  const read = useLiveQuery({key: r.key, url, intervalMs: r.pollMs, enabled: Boolean(mode) && on});
  // Retry asks the service now (a kept failed answer is not re-served), then the query takes that answer
  const retry = async () => { await getJson(url).catch(() => null); return read.refetch(); };
  return {...read, retry};
}

/** T-2507 (restored 11 Nov 2026): when this viewer last looked at the Desk (this browser only): read once on arrival,
 *  written when the page is hidden or left; the sections say how many rows are new since then. */
export const LAST_LOOK_KEY = 'mia.desk.lastLook';
function useLastLook(live) {
  const [since, setSince] = useState(null);
  useEffect(() => {
    if (!live) return undefined;
    try { const v = Number(window.localStorage.getItem(LAST_LOOK_KEY)); setSince(v > 0 ? v : null); } catch { /* convenience only */ }
    const save = () => { try { window.localStorage.setItem(LAST_LOOK_KEY, String(Date.now())); } catch { /* convenience only */ } };
    const onHide = () => { if (document.visibilityState === 'hidden') save(); };
    document.addEventListener('visibilitychange', onHide);
    window.addEventListener('pagehide', save);
    return () => { save(); document.removeEventListener('visibilitychange', onHide); window.removeEventListener('pagehide', save); };
  }, [live]);
  return since;
}

/** T-1607 (restored): the tab title counts what needs you in Ideas (a new alert). */
function useTabCount(body, live) {
  const n = live ? needsYouCount(body) : 0;
  useEffect(() => { setPageTitle(n ? `(${n}) ${baseTitle()}` : null); }, [n]);
  useEffect(() => () => setPageTitle(null), []);
}

function useFocus(body, onSelect, live = true) {
  const [focus, setFocus] = useState(null);
  useEffect(() => {
    if (!live) return undefined;
    setFocus(focusFromSearch(window.location.search));
    const on = ev => setFocus(String(ev?.detail?.id || 'latest'));
    window.addEventListener(ALERT_FOCUS_EVENT, on);
    return () => window.removeEventListener(ALERT_FOCUS_EVENT, on);
  }, [live]);
  useEffect(() => {
    if (!focus || !body) return;
    const hit = focusRow(body, focus);
    if (hit) {
      onSelect(hit.key);
      document.querySelector(`[data-testid="desk-row"][data-key="${CSS.escape(hit.key)}"]`)?.scrollIntoView({block: 'nearest'});
    }
    setFocus(null);
  }, [focus, body, onSelect]);
}

/** Owner 12 Nov 2026 (T-3402): why the row fired (or what fires it), the levels to watch and its chart, as served. */
export function RowCase({view}) {
  if (!view || (!view.why.length && !view.levels.length && !view.chartHref)) return null;
  return <div className={styles.rowCase} data-testid="desk-row-case">
    {view.why.length ? <><h3 className={styles.caseSub}>{view.whyTitle}</h3>
      <ul className={styles.whyList} data-testid="desk-case-fired">{view.why.map(w => <li key={w}>{w}</li>)}</ul></> : null}
    {view.levels.length ? <><h3 className={styles.caseSub}>Levels to watch</h3>
      <dl className={styles.facts} data-testid="desk-case-levels">{view.levels.map(l => <div key={l.key || l.name} data-level={l.key}>
        <dt>{l.name}</dt><dd><span className="num">{l.value}</span>{l.sub ? <span className={styles.dim}> {l.sub}</span> : null}</dd></div>)}
      </dl></> : null}
    {view.chartHref ? <a className="ui-btn" href={view.chartHref} data-testid="desk-case-chart">Chart ›</a> : null}
  </div>;
}

/** T-3611 step 5: the alert's news context, drawn apart from the setup's own status: a warning, never an invalidation. */
export function NewsBox({news}) {
  if (!news) return null;
  return <div className={styles.rowCase} data-testid="desk-case-news" data-kind="news-warning" data-tone={news.tone}>
    <h3 className={styles.caseSub}>News at the alert</h3>
    <p className={styles.why} data-testid="desk-news-text">{news.text}</p>
    {news.links.length ? <ul className={styles.whyList} data-testid="desk-news-links">{news.links.map(l =>
      <li key={l.url}>{safeHttpUrl(l.url) ? <a href={safeHttpUrl(l.url)} target="_blank" rel="noopener noreferrer">{l.title}</a> : l.title}{l.official ? ' (official)' : ''}</li>)}</ul> : null}
    {news.later.map(w => <p key={w} className={styles.why} data-testid="desk-news-later">{w}</p>)}
    {news.note ? <p className={styles.dim}>{news.note}</p> : null}
  </div>;
}

/** `take`: owner 12 Nov 2026, a live idea's "Take this?" summary (./TakeThis.jsx); it carries the row's entry, stop,
 *  T1 and verdict, so the plain numbers and why line are drawn only for any other row, and the served case (RowCase)
 *  adds why it fired and the further levels. A row with a case shows it in place of its numbers (the list has them). */
export function DeskCase({row, now, actions = null, take = null}) {
  if (!row) return <p className={styles.dim} data-testid="desk-case-empty">Select a row</p>;
  const age = ageText(row.at, now);
  const view = caseView(row, {take: Boolean(take)});
  return <section className={styles.case} data-testid="desk-case" data-key={row.key} aria-label={row.label}>
    <h2 className={styles.caseHead}>{row.label} <span className="ui-chip" data-tone={toneOf(row.status) === 'warn' ? 'act' : toneOf(row.status)}>{row.status}</span></h2>
    {take}
    {!take && !view && row.numbers?.length ? <dl className={styles.facts}>
      {row.numbers.map(n => <div key={n.name}><dt>{n.name}</dt><dd className="num">{n.value}</dd></div>)}
    </dl> : null}
    {age ? <p className={styles.dim}>{`${age} ago`}</p> : null}
    {!take && row.why && !view?.why.length ? <p className={styles.why} data-testid="desk-case-why">{row.why}</p> : null}
    <RowCase view={view} />
    <NewsBox news={newsView(row)} />
    {row.href ? <a className="ui-btn" href={row.href}>Open on Trades ›</a> : null}
    {actions}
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
  const openHelp = () => drawer.open({id: 'desk-help', title: 'Ideas help', body: <DeskHelp onTour={tour.start} cardTitles={caseCardTitles()} />});
  useDeskKeys({sections, rows, selected, select: setSelected, openHelp,
    openChart: () => clickIn('[data-testid="case-chart"]'), copy: () => clickIn('[data-testid="idea-case-head"] [data-copy-state]')});
  return <span className={styles.tools}>
    <TourChip tour={tour} />
    {/* owner 10 Nov 2026 (too many ?): a "?" only explains a figure; this opens the Desk's keys, tour and glossary */}
    <button type="button" className="ui-btn" data-testid="desk-help-open" title="Ideas help: keys, tour and glossary" onClick={openHelp}>Keys and tour</button>
    <DeskTour tour={tour} />
  </span>;
}

/** T-3293: the banner of another day's Desk, with the way back to the live one. */
export function DayBanner({banner}) {
  if (!banner) return null;
  return <p className={styles.banner} role="status" data-testid="desk-day-banner" data-simulated={banner.simulated ? 'true' : undefined}>
    <span>{banner.text}</span><a className="ui-btn" href={banner.href} data-testid="desk-live-link">{banner.link} ›</a></p>;
}

const SEGMENT_KEY = 'mm.desk.segment';   // owner 13 Nov 2026: this browser's instrument / side choice

export function DeskScreen({body, error = '', updatedAt = null, onRetry = null, now = null, mode = {kind: 'live'}, closed = false, lastSession = null}) {
  const live = !mode || mode.kind === 'live';
  const [selected, setSelected] = useState(null);
  const [mine, setMine] = useState(false);   // T-3144 (restored): the My strategy filter, nothing hidden until asked
  const [replayAt, setReplayAt] = useState(null);   // T-3293: the replay slider's minute (null = the whole day)
  const [readOnly, setReadOnly] = useState(true);   // a write button only on the owner's own machine (as the case's)
  useEffect(() => { setReadOnly(!isTrustedAppHostname(window.location.hostname)); }, []);
  const steps = useMemo(() => (mode?.kind === 'replay' ? replaySteps(body) : []), [body, mode?.kind]);
  const all = useMemo(() => deskSections(rowsAt(body, replayAt)), [body, replayAt]);
  const mineCount = myStrategyCount(all);
  const [inst, setInst] = useState('all'), [side, setSide] = useState('all');   // owner 13 Nov 2026: segment buttons
  const [idx, setIdx] = useState('all');   // T-3660: the index filter under Index options
  useEffect(() => { try { const v = JSON.parse(window.localStorage.getItem(SEGMENT_KEY) || '{}');
    if (INSTRUMENTS.some(([k]) => k === v.inst)) setInst(v.inst); if (SIDES.some(([k]) => k === v.side)) setSide(v.side);
    if (INDEX_CHOICES.some(([k]) => k === v.idx)) setIdx(v.idx); } catch { /* defaults */ } }, []);
  const choose = (next) => { const v = {inst, side, idx, ...next}; setInst(v.inst); setSide(v.side); setIdx(v.idx);
    try { window.localStorage.setItem(SEGMENT_KEY, JSON.stringify(v)); } catch { /* the choice lasts this visit */ } };
  const counts = segmentButtonCounts(mine && mineCount ? onlyMine(all) : all, inst, side, idx);
  const sections = offMarketSections(segmentSections(mine && mineCount ? onlyMine(all) : all, inst, side, idx), lastSession, live && closed);
  const since = useLastLook(live);
  useTabCount(body, live);
  useFocus(body, setSelected, live);
  const rows = sections.flatMap(s => s.rows);
  const row = rows.find(r => r.key === selected) || defaultRow(sections);   // the old Desk: the first idea opens by itself
  const tools = useDeskTools(sections, rows, row?.key ?? null, setSelected);
  // T-3637: a last-session row (off-market) is a record: no Take this?, no buttons
  const eventId = String(row?.key || '').startsWith('last:') ? null : eventIdOf(row);
  const rootRef = useRef(null);
  useEffect(() => {
    // T-2419: a row picked below the fold reveals its case; beside the list the case column is sticky and already in
    // view, so only the shell's page scroller moves, and only when the case head is out of view (one-column widths)
    const surface = rootRef.current?.closest('#shell-content');
    const head = rootRef.current?.querySelector('[data-testid="desk-case"]');
    if (selected && surface && head) surface.scrollTop += caseRevealDelta(surface.getBoundingClientRect(), head.getBoundingClientRect());
  }, [selected]);
  const lines = partLines(body), next = scannerLine(body, now);
  const head = <div className={styles.head}>
    {error && body ? <p className={styles.warn} role="status" data-testid="desk-read-stale">{`Could not read Ideas just now; these rows are the last view read. ${lastGoodText(updatedAt)}`}</p> : null}
    {lines.map(l => <p key={l.key} className={styles.warn} role="alert" data-testid="desk-part-error">{l.text}</p>)}
    {!live && body?.day?.text ? <p className={styles.dim} data-testid="desk-day">{body.day.text}</p> : null}
    {next ? <p className={styles.dim} data-testid="desk-scanner">{next}</p> : null}
    <div className={styles.segments} data-testid="desk-segments">
      {[['inst', INSTRUMENTS, inst, 'Instrument'], ['side', SIDES, side, 'Side']].map(([id, opts, cur, name]) =>
        <div key={id} role="group" aria-label={name} className={styles.segRow}>
          {opts.map(([k, label]) => <button key={k} type="button" className="ui-btn" aria-pressed={cur === k} data-segment={`${id}:${k}`}
            title={id === 'inst' ? segmentCountWords(k, side, counts.inst[k]) : segmentCountWords(inst, k, counts.side[k])}
            onClick={() => choose({[id]: k})}>{label} {counts[id][k]}</button>)}
          {id === 'side' && noSideWords(counts) ? <span className={styles.dim} data-testid="desk-no-side">{noSideWords(counts)}</span> : null}
        </div>)}
      {inst === 'index' ? <div role="group" aria-label="Index" className={styles.segRow} data-testid="desk-index-filter">
        {INDEX_CHOICES.map(([k, label]) => <button key={k} type="button" className="ui-btn" aria-pressed={idx === k} data-segment={`idx:${k}`}
          onClick={() => choose({idx: k})}>{label} {counts.idx[k]}</button>)}
      </div> : null}
      <p className={styles.dim} data-testid="desk-segment-count">{segmentCountWords(inst, side, counts.inst[inst])}</p>
    </div>
    {mineCount || mine ? <button type="button" className="ui-btn" aria-pressed={mine} data-testid="my-strategy-filter" onClick={() => setMine(on => !on)}>
      {mine ? 'Show all ideas' : `My strategy only (${mineCount})`}</button> : null}
    {mode?.kind === 'replay' ? <ReplaySlider steps={steps} at={replayAt} onAt={setReplayAt} /> : null}
    {live ? tools : null}
  </div>;
  const list = !body ? (error ? <div data-testid="desk-read-error"><ReadError what="Ideas" lastGood={lastGoodText(updatedAt)} onRetry={onRetry} /></div>
    : <p role="status" data-testid="desk-loading">Reading Ideas…</p>)
    : <DeskRows sections={sections} now={now} selected={row?.key ?? null} onSelect={setSelected} head={head} since={since} />;
  // round 2 (owner 8 Nov: more information, less text): one KPI line, numbers only, as served. Owner 10 Nov: no index
  // line (the header ticker has NIFTY and BANK NIFTY) and no positions or risk (Trades has them)
  const kpis = kpiLine(body);
  return <div ref={rootRef} className={styles.root} data-testid="desk-view" data-version={body?.version || ''} data-mode={mode?.kind || 'live'}>
    <DayBanner banner={dayBanner(body, mode)} />
    {kpis.length ? <div className={styles.top} data-testid="desk-top">
      <p className={styles.kpis} data-testid="desk-kpis">{kpis.map((k, i) => <span key={k.key} data-kpi={k.key}>{i ? ' · ' : ''}{k.text}</span>)}</p>
    </div> : null}
    <PageLayout label="Ideas" list={list}>
      <DeskCase row={row} now={now} actions={live && !String(row?.key || '').startsWith('last:') ? <WaitingActions row={row} readOnly={readOnly} onDone={onRetry} /> : null}
        take={eventId && live ? <TakeThis key={eventId} row={row} eventId={eventId} viewVersion={body?.version || ''} /> : null} />
      {eventId && live ? <IdeaCase key={eventId} eventId={eventId} viewVersion={body?.version || ''} now={now} /> : null}
    </PageLayout>
  </div>;
}

const LAST_SESSION = Object.freeze({kind: 'review', day: 'today'});

export default function DeskView() {
  const [mode, setMode] = useState(null);   // the page address is read after mount (no server/client mismatch)
  useEffect(() => { setMode(deskMode(window.location.search)); }, []);
  const read = useDeskViewRead(mode);
  const now = useNow();
  // T-3637: off-market the live page also reads the last session's review (the server names the session in hand)
  const closed = tourPhase(useShellSession()) === 'closed';
  const lastOn = mode?.kind === 'live' && closed;
  const last = useDeskViewRead(LAST_SESSION, lastOn);
  return <DeskScreen body={read.data} error={read.error} updatedAt={read.updatedAt} onRetry={read.retry} now={now} mode={mode || {kind: 'live'}}
    closed={closed} lastSession={lastOn ? last.data || null : null} />;
}
