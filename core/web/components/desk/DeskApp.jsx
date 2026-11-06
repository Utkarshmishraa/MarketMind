'use client';
// T-1574 (owner 24 Oct 2026: merge the Desk into the web app, staged): the Desk as a React page on the one page template
// (components/ui/PageLayout: KPI strip, list column, the case header over the card grid, the one drawer). Every row,
// lane, step, fact, word and number comes from the Desk's own pure logic (desk-core.js imports desk-model.js,
// desk-view.js, desk-format.js, desk-ai.js, desk-review.js); the reads and writes are the old Desk's endpoints. T-1645:
// the Desk at /orchestrator (the old framed Desk is deleted). Decision support only:
// nothing is ordered; Track / Reject record a decision.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import PageLayout from '@/components/ui/PageLayout';
import ReadError from '@/components/ui/ReadError';
import {lastGoodText} from '@/lib/read-failure';
import {caseRevealDelta} from '@/lib/case-reveal';
import {useDrawer} from '@/components/ui/Drawer';
import {LAYOUT} from '@/lib/ui-layout.js';
import {breakpointFor} from '@/lib/ui-core/breakpoint.js';
import {markRefreshed, useMiaRefresh} from '@/lib/mia-refresh';
import {ALERT_FOCUS_EVENT, focusFromSearch, NO_ACTIVE_ALERTS} from '@/components/alerts-global/alert-count';
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {fetchShellMachine} from '@/lib/use-shell-status';
import {deskKpis} from './desk-kpis';
import {M, V, REVIEW, ackState, deskReadOnly} from './desk-core';
import {useCaseDetail, useDeskNow, useDeskReads, useDeskRefresh} from './useDeskReads';
import {useDeskActions} from './useDeskActions';
import {useAiCore} from './AiNote';
import {useAiHidden} from '@/lib/ai-visibility';
import DeskList, {laneFoldKeys, useDeskFolds} from './DeskList';
import DeskCase from './DeskCase';
import {caseCards, pendingCaseCards} from './deskCards';
import ReviewDrawer, {REVIEW_KEY} from './ReviewDrawer';
import {DeskWatching} from './ReviewSections';
import {useDeskLive} from './DeskLive';
import NiftyDrawer from './NiftyDrawer';
import {DeskLiveProvider} from './DeskLive';
import styles from './Desk.module.css';
// T-1601 (part B): TEST replay, the alert cap / flood line, the chart, the phone and the in-page Desk's sound
import {useDeskTest} from './useDeskTest';
import {AlertLine, CapLine, TestBanner, TestSwitch, useAlertMarks} from './DeskTools';
import {DeskChartKeys} from './DeskChart';
import {BootMask, PhoneTabs, useBootHold, usePhoneBack, usePhoneTab} from './DeskPhone';
import {useDeskInPage} from '@/components/alerts-global/desk-presence';
// T-1607 (part C): keys, the help sheet, the first-run tour and the tab title's CRITICAL count
import {DeskHelp, DeskTour, TourChip, caseCardTitles, useDeskKeys, useDeskTour} from './DeskKeys';
import {baseTitle, setPageTitle} from '@/components/alerts-global/tab-title';
import {readLearn, writeLearn} from '@/components/shell/learn';
import AfterExitCard from './AfterExitCard';
import ScannerLine from './ScannerLine';
import TomorrowWatchlist from './TomorrowWatchlist';

/** T-2507 (design 8.4.6): when this viewer last looked at the Desk (per-viewer convenience, this browser only): read once
 *  on arrival, written when the page is hidden or left. null = no earlier look known. */
export const LAST_LOOK_KEY = 'mia.desk.lastLook';
function useLastLook() {
  const [since] = useState(() => { try { const v = Number(window.localStorage.getItem(LAST_LOOK_KEY)); return v > 0 ? v : null; } catch { return null; } });
  useEffect(() => {
    const save = () => { try { window.localStorage.setItem(LAST_LOOK_KEY, String(Date.now())); } catch { /* convenience only */ } };
    const onHide = () => { if (document.visibilityState === 'hidden') save(); };
    document.addEventListener('visibilitychange', onHide);
    window.addEventListener('pagehide', save);
    return () => { save(); document.removeEventListener('visibilitychange', onHide); window.removeEventListener('pagehide', save); };
  }, []);
  return since;
}

/** T-1261: how long an Alerts-button focus flashes its card (or shows "No active alerts"): 3 s, under 3 flashes a second. */
export const FOCUS_FLASH_MS = 3000;

function RowButtons({rows, empty, extra, onSelect}) {
  const drawer = useDrawer();
  if (!rows.length) return <p className={styles.state}>{empty}</p>;
  return <ul className={styles.drawlist}>{rows.map(r => <li key={r.key}>
    <button type="button" className="ui-btn" data-key={r.key} title="Select this row" onClick={() => { drawer.close(); onSelect(r.key); }}>
      {`${r.name}${extra ? ` · ${extra(r)}` : r.chip ? ` · ${r.chip.text}` : ''}`}</button></li>)}</ul>;
}

function kpiDetail(k, desk, reads, now, onSelect) {
  const lane = id => desk.lanes.find(l => l.id === id) || {rows: [], total: 0};
  if (k.id === 'decide') return <RowButtons rows={lane('decide').rows} empty={lane('decide').empty || M.laneEmpty('decide')} onSelect={onSelect} />;
  // T-3068: the rows here wait for entry; the paper trades themselves are on Backtest > Paper
  if (k.id === 'watch') return <><a className="ui-btn" href="/paper-ledger" data-testid="desk-paper-trades-link">Paper trades today ›</a>
    <RowButtons rows={lane('watch').rows} empty={M.laneEmpty('watch')} extra={r => r.desk?.reason || r.chip?.text || ''} onSelect={onSelect} /></>;
  if (k.id === 'alerts') {
    const d = M.deskDayLine(desk, reads.monitor), s = reads.monitor?.alert_stats;
    return <div data-testid="desk-alerts-detail"><p className={styles.notice}>{d.text}</p>
      {s ? <p className={styles.notice}>{`Alert load: ${s.current_window} alerts in the last ${s.window_minutes} min (${String(s.level).toUpperCase()})`}</p> : null}
      {d.details.map((l, i) => <p key={i} className={styles.notice}>{l.text}</p>)}
      {d.details.length ? <p className={styles.state}>{d.details[0].why}</p> : null}
      {d.kept.rows.length ? <div><p className={styles.state}>{`Kept for review (not sent to you): ${d.kept.rows.length}${d.kept.more ? ` newest of ${d.kept.rows.length + d.kept.more}` : ''}`}</p>
        {d.kept.rows.map((r, i) => <p key={i} className={styles.notice}>{r.text}</p>)}</div> : null}
      <p className={styles.notice}>{d.info ? `${d.info} ` : 'No info alerts today. '}<ReviewAt section="alerts" title="Review → Alert history: every alert today">Alert history</ReviewAt></p>
      <p className={styles.notice}>{V.DECIDE_NOTE}</p></div>;
  }
  if (k.id === 'room') {
    const loss = M.lossPatternBanner(reads.riskDay?.pattern || null, now);
    return <div data-testid="desk-room-detail"><p className={styles.notice}>{[k.value, k.change].filter(Boolean).join(' · ') || k.reason}</p>
      {loss ? <p className={styles.notice}>{`${loss.head || 'Loss check unknown'}: ${loss.text}`}</p> : null}
      <p className={styles.advisory}>{M.ADVISORY_TEXT}. Your net today, after charges, is on Trades.</p>
      <a className="ui-btn" href="/personal-trades">Trades ›</a></div>;
  }
  if (k.id === 'nifty') return <NiftyDrawer />;   // T-1601: bias and context (reads the live Desk); the plan lives on the Dashboard
  return null;
}

/** T-2507: `?review=alerts|today` opens the Review on that section (the alert rail's "see all", the Dashboard's "Ideas today"). */
function ReviewFromUrl({src, now}) {
  const drawer = useDrawer();
  const done = useRef(false);
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const section = REVIEW.sectionFromSearch(window.location.search);
    if (!section) return;
    try { window.localStorage.setItem(REVIEW_KEY, section); } catch { /* preference only */ }
    openReview(drawer, src, now);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

const openReview = (drawer, src, now) => drawer.open({id: 'desk-review', title: 'Review', body: <ReviewDrawer src={src} now={now} />});
/** A button that opens the Review on one section (the old Desk's "Alert history" in the Decide drawer). */
function ReviewAt({section, title, children}) {
  const drawer = useDrawer();
  const live = useDeskLive();
  return <button type="button" className="ui-btn" title={title} onClick={() => {
    try { window.localStorage.setItem(REVIEW_KEY, section); } catch { /* preference only */ }
    drawer.close(); openReview(drawer, live?.src, live?.now);
  }}>{children}</button>;
}
function ReviewButton({src, now}) {
  const drawer = useDrawer();
  return <button type="button" className="ui-btn" data-testid="desk-review-open" onClick={() => openReview(drawer, src, now)}>Review</button>;
}
function WatchingButton() {
  const drawer = useDrawer();
  return <button type="button" className="ui-btn" data-testid="desk-watching-open" onClick={() => drawer.open({id: 'desk-watching', title: 'Watching', body: <DeskWatching />})}>Watching</button>;
}
/** The Desk's keys (inside the page template: the drawer's context); `?` opens the help sheet. */
function DeskKeys({ctx, tour, src, now}) {
  const openHelp = useHelp(tour, src, now);
  useDeskKeys({...ctx, openHelp});
  return null;
}
/** ? : the Desk's help sheet (keys, sound, tour, glossary, Review) in the drawer; key ? opens it too. */
function useHelp(tour, src, now) {
  const drawer = useDrawer();
  return () => (drawer.openId === 'desk-help' ? drawer.close()
    : drawer.open({id: 'desk-help', title: 'Desk help', body: <DeskHelp onTour={tour.start} onReview={() => openReview(drawer, src, now)} learn={tour.learn} onLearn={tour.toggleLearn} cardTitles={caseCardTitles()} />}));
}
function HelpButton({tour, src, now}) {
  const onHelp = useHelp(tour, src, now);
  return <button type="button" className="ui-btn" data-testid="desk-help-open" aria-haspopup="dialog" aria-label="Desk help: keys, glossary, tour, alert settings"
    title="Desk keys, the glossary, the tour, Learn mode and the alert settings" onClick={onHelp}>?</button>;
}

export default function DeskApp() {
  const now = useDeskNow();
  const [phase, setPhase] = useState(null);
  const [selected, setSelected] = useState(null);
  const selectedKind = useRef(null);
  const reads = useDeskReads({outcomes: phase === 'closed' || selectedKind.current === 'closed'});
  const test = useDeskTest();
  const phoneTab = usePhoneTab();
  const lastLook = useLastLook();
  useDeskInPage();
  // the page renders only in the browser (app/orchestrator/page.jsx picks the Desk in an effect), so the first render knows the screen
  // T-1917: the shell's machine read (shared cache) says whether this request may act (a tester never may)
  const machine = useQuery({queryKey: QUERY_KEYS.shellMachine, queryFn: fetchShellMachine, staleTime: 15_000,
    refetchOnWindowFocus: false, retry: false}).data;
  const readScreen = () => { const bp = breakpointFor(window.innerWidth, LAYOUT, window.innerHeight); return {bp, phone: bp === 'phone'}; };
  const [screen, setScreen] = useState(readScreen);
  const env = {...screen, readOnly: deskReadOnly(window, machine)};
  const [folds, setFold] = useDeskFolds(env.phone);
  const rootRef = useRef(null);
  useEffect(() => {
    const read = () => setScreen(readScreen());
    read();
    window.addEventListener('resize', read);
    return () => window.removeEventListener('resize', read);
  }, []);
  const actions = useDeskActions(env.readOnly);
  const refresh = useDeskRefresh();
  const aiCore = useAiCore();
  const aiHidden = useAiHidden();   // T-1082: the owner's demo switch
  // T-1645: the old Desk's Learn mode (one Learn line per case step), on the app's ONE Learn preference (the header's
  // Learn mode, components/shell/learn.js); the Desk's help sheet switches it too
  const [learn, setLearnOn] = useState(() => readLearn());
  const toggleLearn = useCallback(() => setLearnOn(on => { writeLearn(!on); return !on; }), []);
  useMiaRefresh(() => refresh());
  useEffect(() => { if (reads.at.monitor) markRefreshed(reads.at.monitor); }, [reads.at.monitor]);

  const acks = useMemo(() => ackState(reads.acks, now), [reads.acks, now]);
  const isAcked = useCallback(g => acks.isAcked(g) || actions.localAcks.has(String(g?.id)), [acks, actions.localAcks]);
  const thin = useRef(new Map());
  const src = useMemo(() => M.srcBundle({...reads, testQueue: test.queue}), [reads, test.queue]);
  const desk = useMemo(() => M.buildDesk(src, {now, isAcked, isSnoozed: acks.isSnoozed,
    thinShown: (key, raw) => M.stickyVerdict(thin.current, key, raw, reads.at.monitor || 0), loading: !reads.monitor && !reads.monitorError, ...test.opts}),
  [src, now, isAcked, acks, reads.at.monitor, reads.monitor, reads.monitorError, test.on, test.cap, test.capOpen, test.loading, test.error, test.opts.testEmpty, test.noRun]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setPhase(desk.phase?.id || null); }, [desk.phase?.id]);
  useEffect(() => { aiCore.observeRows(desk.rows); }, [desk.rows, aiCore]);

  // the load-time choice waits for /monitor (or its failure), so a faster source never pre-empts the CRITICAL row
  const lastRows = useRef(new Map());
  desk.rows.forEach(r => lastRows.current.set(r.key, r));
  useEffect(() => {
    if (env.phone || !(reads.monitor || reads.monitorError)) return;
    if (!selected || (!desk.byKey.has(selected) && !lastRows.current.has(selected))) setSelected(M.defaultSelection(desk));
  }, [desk, selected, env.phone, reads.monitor, reads.monitorError]);

  // T-1261: the Alerts button's focus request (?focus= on arrival, or its event while the page is open)
  const [focusReq, setFocusReq] = useState(null);
  useEffect(() => {
    setFocusReq(focusFromSearch(window.location.search));
    const onFocus = ev => setFocusReq(String(ev?.detail?.id || 'latest'));
    window.addEventListener(ALERT_FOCUS_EVENT, onFocus);
    return () => window.removeEventListener(ALERT_FOCUS_EVENT, onFocus);
  }, []);
  // T-1261 (owner 30 Oct): the alerted card opens (its lane unfolded), scrolls into view and flashes for FOCUS_FLASH_MS;
  // with no alert waiting the Desk says "No active alerts" for the same time
  const [focusMark, setFocusMark] = useState(null);   // {key} | {none: true}
  useEffect(() => {
    if (!focusReq || !reads.monitor) return;
    const hit = M.focusTarget(desk, focusReq, isAcked);
    // T-2507 B2: an alert on a trade of yours opens that trade on Trades (its one home), never a Desk copy
    const trades = M.tradeFocusHref(hit);
    // T-3092: the icon asks for the waiting idea's card; an idea not on this list must not throw the page to Trades because
    // a stop of yours is the newest critical (gate 6 Nov: the rail closed under the click). The stop keeps its own link.
    if (trades && hit.fallback) { setFocusReq(null); return; }
    if (trades) { setFocusReq(null); window.location.assign(trades); return; }
    if (hit) {
      laneFoldKeys(hit.row.lane).forEach(k => { if (folds[k] === false) setFold(k, true); });
      setSelected(hit.key);
    }
    setFocusMark(hit ? {key: hit.key} : {none: true});
    setFocusReq(null);
  }, [focusReq, desk, reads.monitor, isAcked]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!focusMark) return undefined;
    if (focusMark.key) {
      const node = [...(rootRef.current?.querySelectorAll('[data-testid="desk-row"]') || [])].find(n => n.getAttribute('data-key') === focusMark.key);
      node?.scrollIntoView({block: 'nearest'});
    }
    const t = setTimeout(() => setFocusMark(null), FOCUS_FLASH_MS);
    return () => clearTimeout(t);
  }, [focusMark]);

  const base = selected ? desk.byKey.get(selected) || lastRows.current.get(selected) || null : null;
  selectedKind.current = base?.kind || null;
  const detail = useCaseDetail(M.caseDetailNeeded(base, reads.monitor?.view) ? base.src.event_id : null);
  const row = base ? {...M.withCaseDetail(base, detail, reads.monitor?.view), gone: !desk.byKey.has(base.key)} : null;
  useEffect(() => {
    if (!selected) return;
    const surface = rootRef.current?.closest('#shell-content');
    const head = rootRef.current?.querySelector('[data-testid="desk-case"]');
    if (!surface || !head) return;
    // T-2086: a row selected below the fold must reveal its case. T-2419 (owner 30 Oct: selecting a card far down the
    // list jumped the page to the top and lost the list position): beside the list the case column is sticky and already
    // in view, so the page moves only when the case head is really out of view (one-column widths). Move only the shell's
    // page scroller; scrollIntoView can also pan clipped outer ancestors.
    surface.scrollTop += caseRevealDelta(surface.getBoundingClientRect(), head.getBoundingClientRect());
  }, [selected]);
  const glossary = reads.dayPolicy && typeof reads.dayPolicy.glossary === 'object' ? reads.dayPolicy.glossary : null;
  const openIdea = useCallback(ideaId => { const hit = desk.rows.find(r => r.ideaId === ideaId && r.key !== selected); if (hit) setSelected(hit.key); }, [desk, selected]);

  const steps = row ? M.caseSteps(row, src, {now, isAcked, isSnoozed: acks.isSnoozed, readOnly: env.readOnly}) : null;
  const T = row ? V.ticketOf(row, steps, src, now) : null;   // T-1601: the phone opens the same case (full width, ‹ Back)
  const head = row && T ? V.caseHead(row, steps, T, src, {now, phase: desk.phase}) : null;
  const kpis = deskKpis(desk, reads, now).map(k => ({...k, detail: kpiDetail(k, desk, reads, now, setSelected)}));
  const loading = !reads.monitor && !reads.monitorError;
  // T-1607: the old Desk's state lines; T-1645: + its tools-line pills as lines: the alert load (amber / red), the advisory
  // entry count once reached; T-2507: the losing-streak warning (advisory). Backtest staleness rides on each idea's Past
  // results chip, not a banner.
  const lines = [...V.stateLines({desk, monitor: reads.monitor, monitorError: reads.monitorError, src, now}), V.alertLoadLine(reads.monitor),
    V.entriesLine(M.stripFacts(src, now, desk.phase)), V.lossLine(M.lossPatternBanner(reads.riskDay?.pattern || null, now))].filter(Boolean);
  const back = useCallback(() => setSelected(null), []);
  usePhoneBack(env.phone && Boolean(row), back);
  useAlertMarks(desk, {test: test.on, readOnly: env.readOnly});
  const offQueueRow = () => setSelected(s => (s && /^q:/.test(s) ? null : s));   // a live / TEST idea row leaves with its data
  // T-1601: on a phone the tabs and the list sit under the Desk's tools; a tapped row's case replaces them (‹ Back)
  const tourState = useDeskTour(desk.phase?.id || null);
  const tour = useMemo(() => ({...tourState, learn, toggleLearn}), [tourState, learn, toggleLearn]);   // the help sheet's Learn switch rides along
  const keyCtx = {desk, row, selected, isAcked, actions, readOnly: env.readOnly, select: setSelected,
    unfold: id => laneFoldKeys(id).forEach(k => { if (folds[k] === false) setFold(k, true); })};
  // T-1607: the tab title counts every unacknowledged CRITICAL (any section or none); the shell's "(!)" flash wins over it
  const crit = desk.critical?.length || 0;
  useEffect(() => { setPageTitle(M.composeTitle(crit, baseTitle())); }, [crit]);
  useEffect(() => () => setPageTitle(null), []);
  // Part 9 (owner 4 Nov 2026): Review, Watching and Live | TEST data are one right-aligned group at the top of the list,
  // above its first row (visible without scrolling; it wraps on a phone)
  const views = <><ReviewButton src={src} now={now} /><WatchingButton /><TestSwitch test={test} onChange={offQueueRow} /></>;
  const list = <DeskList desk={env.phone ? phoneTab.list(desk) : desk} selected={selected} flash={focusMark?.key || null} glossary={glossary} onSelect={setSelected} bp={env.bp} phone={env.phone} folds={folds} setFold={setFold}
    isAcked={isAcked} laneFoot={lane => <CapLine lane={lane} test={test} />} since={lastLook} riskDay={reads.riskDay} controls={views} />;
  const top = (
    <>
      <div className={styles.switchbar} data-testid="desk-switch">
        <TourChip tour={tour} />
        <HelpButton tour={tour} src={src} now={now} />
      </div>
      <TestBanner test={test} />
      {/* T-1607: the Desk's state lines, urgent first (desk-view.js stateLines, as the old Desk) */}
      {/* T-2558: the Desk's own list read failing is the shared failed-read face: the last good rows' time, Retry for that
          read only (the rows stay as last read; the raw reason is the line's title in desk-view, never on the face) */}
      {lines.map(ln => (ln.key === 'mon' ? <div key="mon" data-testid="desk-monitor-down">
        <ReadError what="the Desk's ideas (the ideas service did not answer)" lastGood={lastGoodText(reads.at.monitor)} onRetry={() => refresh('monitor')} /></div>
        : <p key={ln.key} className={styles.stateline} data-tone={ln.tone} role={ln.tone === 'bad' ? 'alert' : 'status'} title={ln.title}
        data-testid={ln.key === 'loss' ? 'loss-warning' : `desk-state-${ln.key}`}>{ln.text}</p>))}
      {focusMark?.none ? <p className={styles.stateline} role="status" data-testid="desk-focus-none">{NO_ACTIVE_ALERTS}</p> : null}
      {/* T-993: for the window after a personal exit, his own re-entry record on the same underlying (advisory) */}
      <AfterExitCard afterExit={reads.monitor?.closed_today?.day?.after_exit} now={now} />
      {/* T-2686: the scanner shortlist (stage 1 of the ideas funnel): the stocks analysed first, and why */}
      <ScannerLine scanner={reads.watch?.scanner} />
      {/* T-2771: Tomorrow's watchlist (RESEARCH), before the open only */}
      <TomorrowWatchlist block={reads.plan?.tomorrow_watchlist} />
      <DeskTour tour={tour} />
      <DeskKeys ctx={keyCtx} tour={tour} src={src} now={now} />
      <ReviewFromUrl src={src} now={now} />
      <AlertLine desk={desk} isAcked={isAcked} actions={actions} readOnly={env.readOnly} onSelect={setSelected} />
      <DeskChartKeys row={row} test={test.on} />
      {env.phone && !row ? <><PhoneTabs desk={desk} tab={phoneTab.tab} onTab={phoneTab.setTab} />{list}</> : null}
      {row && head ? <DeskCase row={row} head={head} steps={steps} readOnly={env.readOnly} actions={actions} test={test.on} onBack={env.phone ? back : null} />
        : env.phone ? null : <p className={styles.empty} data-testid="desk-case-empty">{loading ? 'Loading desk…' : 'Select a row'}</p>}
      {row && row.src?._detail === 'error' ? <p className={styles.note} title={`GET /inbox/${row.src.event_id}: ${row.src._detail_reason || 'network'}`}>Evidence read failed · retrying</p> : null}
    </>
  );
  const live = useMemo(() => ({desk, reads, src, now, select: setSelected, readOnly: env.readOnly, setTest: test.set, showTestRun: test.pick}), [desk, reads, src, now, env.readOnly, test.set, test.pick]);   // T-1601: what drawers read
  const boot = useBootHold(env.phone, reads, test.capAnswered);   // T-937: the phone shows the Desk once, settled
  const cards = row && T ? caseCards(row, {T, steps, head, glossary, isAcked, actions, monitor: reads.monitor, openIdea, aiCore, aiHidden, test: test.on, readOnly: env.readOnly, learn,
    phone: env.phone, budget: reads.budget, riskDay: reads.riskDay, plan: reads.plan, indices: reads.indices, now, staleAfterS: reads.monitor?.config?.quote_stale_seconds ?? null})
    // T-2557: while the first monitor read is pending the case's cards show their titles and skeletons (not on a phone,
    // where the list comes first and a case opens only from a tapped row)
    : loading && !env.phone ? pendingCaseCards() : undefined;
  return (
    <div ref={rootRef} className={styles.root} data-testid="react-desk" data-boot={boot} data-case={row ? row.key : ''} data-test={test.on ? 'true' : undefined} data-phone={env.phone ? 'true' : undefined} data-pending={row?.src?._detail === 'loading' ? 'detail' : ''}>
      <BootMask state={boot} />
      <DeskLiveProvider value={live}>
      <PageLayout label="Desk" kpis={kpis} list={env.phone ? null : list}
        top={top} cards={cards}>{cards ? null : <span />}</PageLayout>
      </DeskLiveProvider>
    </div>
  );
}
