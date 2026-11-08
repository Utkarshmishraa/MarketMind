'use client';
// T-395 / T-1402 / T-2507 (design 8.2) Dashboard, "how is the market moving today, and what is the plan?", on the
// one-layout template: a KPI strip (Opening gap, Market trend, Stocks up / down, Sectors up, Next event, News on your
// trades), cards in urgency order (act: Ideas on the Desk; watch: NIFTY plan, NIFTY 50 today, Bank NIFTY today, Events;
// info: Sectors, Biggest moves, the index heatmap and the phase card: Morning brief / Yesterday's result / Evening recap)
// and the one drawer. Index prices, India VIX, session, Kite, open risk and the day net are NOT here: the header strip
// and Trades show them once; option positions are the Options page's and the stories the News page's.
// The index answer is the shell's one /api/market/indices read (hooks/useMarketIndices, no timer of this page).
// Decides nothing: no Approve/Reject, no buy/sell words; the research drawer opens on demand only.
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {LAYOUT} from '@/lib/ui-layout.js';
import {PageLayout, useDrawer, AgeChip, useAgeNow, useNow, FactTiles, ReadError, Loading} from '@/components/ui';
import {lastGoodText} from '@/lib/read-failure';
import {ageOf} from '@/components/ui/KpiStrip';
import {useNews} from '@/hooks/useNews';
import {dashboardPollIntervals, useIndexCatalogue, useIndexUniverse, useInsightIndices, useWatchlistLive} from './useDashboardData';
import {LIVE_PHASES, useIndexSparks} from './IndexSpark';
import styles from './Dashboard.module.css';
import {
  deskWaiting, eventsView, freshness, marketTrend, movers, newestStamp, prevDayRange, PROVIDER,
  sectorStats, isLoading,
} from './model';
import {breadthView, closedUntil, gapFor} from '@/lib/market-day';

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;
import {dayLabel, istNow, nearestSession} from '@/lib/market-calendar';
import {isAfterClose, phaseAt, phaseAuctionNote} from '@/lib/session-phase';
import {orderedSections, pageOrder} from '@/lib/urgency';
import {LAST_SESSION_SOURCE, lastSessionLabel} from '@/lib/last-session';
import {useMonitor, usePremarketPlan} from './useDashboard';
import {dashboardKpis, newsView} from './template';
import {EventsBody, GlossaryBody, HeatBody, HeatControls, IndexToday, MoversBody, SectorBars, sectorLabel} from './parts';
import ResearchDrawer from './ResearchDrawer';
import NiftyPlanCard, {niftyPlanView, PlanHistory} from './NiftyPlanCard';
import PhaseCard, {phaseCardView} from './PhaseCard';
import {WatchlistItems, WatchlistResults} from '@/components/dashboard/TomorrowWatchlist';
import {watchlistView} from '@/lib/tomorrow-watchlist.js';
import {indexTiles, niftyPlanTiles} from './drawerTiles';
import {useAiHidden} from '@/lib/ai-visibility';

const FAVOURITES = ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100'];
const INDEX_KEY = 'mia.dash.index';
const LAST_CLOSE_KEY = 'mia.dash.last-close.v1';
const PRE_PHASES = new Set(['EARLY', 'PREOPEN']);
const CLOSE_CACHE_PHASES = new Set(['POSTAUCTION', 'CLOSED']);
const CLOSED_PHASES = new Set(['EARLY', 'CLOSED', 'POSTAUCTION', 'HOLIDAY', 'WEEKEND']);
// the news the Dashboard counts: one day, the newest 20 (GET /api/news, hooks/useNews; its own one-minute cadence)
export const DASHBOARD_NEWS = Object.freeze({windowHours: 24, limit: 20});
export const NOT_ADVICE = 'Decision support only: prices and moves, not recommendations. MarketMind never places, modifies or cancels an order.';

function readLastCloseCache() {
  try {
    const value = JSON.parse(window.localStorage.getItem(LAST_CLOSE_KEY) || 'null');
    return value?.version === 1 && value.indices && typeof value.indices === 'object' ? value : {version: 1, indices: {}};
  } catch { return {version: 1, indices: {}}; }
}

function closeRowsFor(items, sessionDate, allowStale = false) {
  return (items || []).filter(item => {
    const stamp = istNow(item.quoteTimestamp);
    return stamp?.date === sessionDate && Number.isFinite(Number(item.currentPrice)) && Number(item.currentPrice) > 0
      && Number.isFinite(Number(item.dayChangePct)) && (item.quoteStatus === 'VALID' || allowStale && item.quoteStatus === 'STALE');
  }).map(({symbol, companyName, sector, currentPrice, dayChangePct, quoteTimestamp}) =>
    ({symbol, companyName, sector, currentPrice, dayChangePct, quoteTimestamp}));
}

const readPref = (key, fallback) => { try { return window.localStorage.getItem(key) || fallback; } catch { return fallback; } };
const writePref = (key, value) => { try { window.localStorage.setItem(key, value); } catch { /* preference only */ } };

/** Pure: everything the page shows, from the raw endpoint bodies, the config and the clock. */
export function buildView({config, now, insight, universe, catalogue, monitor, plan, news, ui}) {
  const phase = phaseAt(config, now);
  const staleSeconds = config?.staleSeconds ?? null;
  const indexRows = (insight?.data?.indices || []).map(r => {
    const previous = r.last_session;
    // T-1086: pre-open, and off-market rows the market-data service built from the last session (KITE_LAST_SESSION,
    // no live Kite read), show that session's close and move, labelled with its day; never as live
    const usePrevious = (['EARLY', 'PREOPEN'].includes(phase.id) || r.source === LAST_SESSION_SOURCE) && previous
      && Number.isFinite(Number(previous.close)) && Number.isFinite(Number(previous.change))
      && Number.isFinite(Number(previous.change_pct)) && Number.isFinite(Number(previous.previous_close));
    return {...r, ...(usePrevious ? {last: previous.close, change: previous.change,
      percent_change: previous.change_pct, previous_close: previous.previous_close,
      move_label: lastSessionLabel(previous.date)} : {}),
    provider: PROVIDER[r.symbol] || null};
  });
  const indexStamp = newestStamp(indexRows.map(r => r.timestamp)) || insight?.data?.orchestrator?.observed_at || null;
  const indexFresh = {...freshness(indexStamp, now, staleSeconds, phase), error: insight?.error || ''};
  if (insight?.error) indexFresh.stale = true;
  const frozen = phaseAuctionNote(phase).text;   // T-2507 audit M4: the one closing-auction note

  const items = universe?.items || [];
  const heatStamp = newestStamp(items.map(i => i.quoteTimestamp));
  const heatFresh = freshness(heatStamp, now, staleSeconds, phase);
  const sectors = sectorStats(items).map(s => ({...s, label: sectorLabel(s.name)}));
  const order = new Map(sectors.map((s, i) => [s.name, i]));
  const byMove = (a, b) => (Number.isFinite(Number(b.dayChangePct)) ? Number(b.dayChangePct) : -Infinity) - (Number.isFinite(Number(a.dayChangePct)) ? Number(a.dayChangePct) : -Infinity);
  let groups;
  if (ui.heatMode === 'move') groups = [{name: '', items: [...items].sort(byMove)}];
  else {
    const map = new Map();
    items.forEach(i => { if (!map.has(i.sector)) map.set(i.sector, []); map.get(i.sector).push(i); });
    groups = [...map.entries()].map(([name, rows]) => ({name, items: rows.sort(byMove), avg: sectors.find(s => s.name === name)?.avg}))
      .sort((a, b) => (order.get(a.name) ?? 999) - (order.get(b.name) ?? 999));
  }

  const verified = (catalogue?.rows || []).filter(r => r.has_members === true);
  const selectable = new Set(verified.map(r => r.provider_symbol));
  const choices = FAVOURITES.filter(s => !(catalogue?.rows || []).length || verified.some(r => r.symbol === s))
    .map(s => ({value: `NSE:${s}`, label: s}));
  const more = verified.filter(r => !FAVOURITES.includes(r.symbol));

  const nifty = indexRows.find(r => r.symbol === 'NIFTY') || null;
  const bank = indexRows.find(r => r.symbol === 'BANKNIFTY') || null;
  const breadth = breadthView(insight);
  const prevRanges = Object.fromEntries(['NIFTY', 'BANKNIFTY'].map(sym => [sym, prevDayRange(plan?.data, sym)]));
  const moverLists = movers(items, ui.moversBasis, 6, phase);
  const planLoading = !plan?.data && !plan?.error;

  return {
    phase, indexRows, indexFresh, nifty, bank, frozen, closed: CLOSED_PHASES.has(phase.id) || isAfterClose(phase.id),
    indexAsOf: indexStamp, indexError: insight?.error || '', indexLoading: !insight?.data && !insight?.error,
    staleSeconds, groups, choices, more, selectable, heatFresh, heatAsOf: heatStamp, heatError: universe?.error || '',
    sectors, breadth, desk: deskWaiting(monitor?.data),
    // which cards exist depends on the monitor (Ideas on the Desk) and the plan (phase card): place them once both answered
    cardsPending: isLoading(monitor) || planLoading || universe?.status === 'LOADING',
    news: newsView(news, monitor?.data), gap: gapFor(nifty, phase), closedUntil: closedUntil(config, phase), prevRanges,
    events: eventsView(plan?.data, plan?.error, phase, phase.next || (isAfterClose(phase.id) ? nearestSession(config?.schedule, phase.date, 1) : null)), trend: marketTrend(plan?.data, now),
    planCard: plan?.data?.session_plan ? niftyPlanView(plan.data.session_plan, nifty?.last ?? null) : null,
    phaseCard: phaseCardView(phase, plan?.data || (plan?.error ? {} : null), insight?.data?.gift_nifty),
    plan: plan?.data, planError: plan?.error || '', planAsOf: plan?.data?.as_of || null, planLoading,
    dashboardAsOf: heatStamp, moverLists,
    readFailures: {
      indices: {error: insight?.error, retry: insight?.refetch, at: insight?.at || indexStamp, what: 'index prices'},
      plan: {error: plan?.error, retry: plan?.refetch || plan?.reload, at: plan?.at || plan?.data?.as_of, what: 'the market plan'},
      companies: {error: universe?.status === 'UNAVAILABLE' || universe?.status === 'DEGRADED' ? universe?.error : '', retry: universe?.refetch, at: universe?.at || heatStamp, what: 'company prices'},
      catalogue: {error: catalogue?.error, retry: catalogue?.refetch, at: catalogue?.at, what: 'the index catalogue'},
      monitor: {error: monitor?.error, retry: monitor?.refetch || monitor?.reload, at: monitor?.at, what: 'waiting ideas'},
    },
  };
}

export function DashboardReadError({failure}) {
  // T-2558: the one failed-read face (components/ui/ReadError, lib/read-failure.js), shared with the Desk
  return <ReadError what={failure.what} lastGood={lastGoodText(failure.at)} onRetry={() => failure.retry?.()} />;
}
export function withReadFailure(card, failure) {
  if (!failure?.error) return card;
  return {...card, state: undefined, reason: undefined,
    body: <DashboardReadError failure={failure} />,
    detail: <><DashboardReadError failure={failure} /><p>{String(failure.error)}</p></>};
}

/** An age chip for a card footer (the shared clock and age rules of the template). */
function CardAge({asOf, staleAfterS, closed}) {
  const now = useAgeNow();
  if (now === null) return null;
  return <AgeChip age={ageOf({asOf, now, staleAfterS, closed})} />;
}

function GlossaryLink() {
  const drawer = useDrawer();
  return <button type="button" className="ui-btn" onClick={() => drawer.open({id: 'glossary', title: 'Glossary · this page', body: <GlossaryBody />})}>Glossary</button>;
}

/**
 * T-1765: the heatmap's size for a grid of `cols` drawn columns (layout.json dashboardHeat). On a listed column count it
 * is wide and every other card one column wide (`narrowSides`). T-2507 (design 8.2): its place is its urgency's, an Info
 * card after the Watch cards (order.json), no longer the second card.
 */
export function heatPlacement(cols) {
  const conf = LAYOUT.dashboardHeat;
  const at = cols ? conf.byCols[String(cols)] : null;
  return at ? {w: at.w, narrowSides: true} : {w: conf.default.w, narrowSides: false};
}

/** The grid's drawn column count (CardGrid publishes it as data-grid-cols once it has fitted its width); null before. */
function useDrawnGridCols(ref) {
  const [cols, setCols] = useState(null);
  useIsoLayoutEffect(() => {
    const root = ref.current;
    if (!root) return undefined;
    const read = () => { const n = Number(root.querySelector('.ui-grid')?.dataset.gridCols) || null; setCols(prev => (prev === n ? prev : n)); };
    read();
    const mo = new MutationObserver(read);
    mo.observe(root, {subtree: true, attributes: true, attributeFilter: ['data-grid-cols']});
    return () => mo.disconnect();
  }, [ref]);
  return cols;
}

/**
 * The cards of this page in reading order (the template places them, each as tall as its content): design 8.2 urgency,
 * act now (Ideas on the Desk), then watch (NIFTY plan, NIFTY 50 today, Bank NIFTY today, Events), then info (Sectors,
 * Biggest moves, the heatmap, the phase card), each level in order.json's phase order.
 */
export function dashboardCards({view, ui, set, universe, sparks = {}, cols = null, pagePhase = 'session', now = Date.now(), pending = false}) {
  const {phase} = view;
  const stale = view.staleSeconds ?? undefined;
  const closed = view.closed;
  const indexAge = row => (row?.timestamp ? {asOf: row.timestamp, staleAfterS: stale, closed} : {});
  const heatAge = view.dashboardAsOf ? {asOf: view.dashboardAsOf, staleAfterS: stale, closed: closed || Boolean(view.frozen)} : {};
  // T-1328: the heatmap heading is the index just picked; the Sectors and Biggest moves cards name the index their
  // figures come from, and say which one is loading while the previous list is still shown
  const picked = String(ui.selected || '').replace(/^NSE:/, '') || universe.name || 'Index';
  const dataIndex = universe.status === 'SWITCHING' ? `${universe.name} (loading ${universe.switchingTo})` : universe.name || 'index';
  // the reading skeleton of an index day card has the final lines (IndexToday reading), so the card keeps its height
  // when the answer lands (it jumped 141 -> 290 px at 1366, t552 T-584)
  const indexCard = (id, row, title, symbol) => {
    const prev = view.prevRanges?.[symbol] || null;
    if (!row && view.indexLoading) return {id, title, urgency: 'watch', body: <IndexToday reading phase={phase} />};
    const can = Boolean(row?.provider) && view.selectable.has(row.provider);
    return {id, title, urgency: 'watch', ...indexAge(row), ...(row ? {} : {state: 'na', reason: view.indexError || 'not in the index feed'}),
      body: <IndexToday row={row} phase={phase} spark={row ? sparks[row.symbol] : undefined} prev={prev} can={can} selected={can && row.provider === ui.selected} onSelect={set.selected} />,
      // T-1943: the drawer shows the day's figures as KPI tiles (the card keeps the day line and range bar)
      detail: <FactTiles tiles={indexTiles(row, now, prev)} label={`${title}: figures`} testId="index-tiles" />};
  };
  const cards = [];
  // T-2555 (owner 1 Nov): Ideas on the Desk and the NIFTY plan are always on the page, in their final places, so the cards
  // after them never move when the monitor and plan reads answer. Each keeps one box: the desk card one line (reading,
  // n waiting, or none waiting), the plan card the plan's three lines (loading, the plan, or why there is none).
  const deskLine = !view.desk && !view.readFailures?.monitor?.error
    ? <span role="status" aria-busy="true">Reading waiting ideas…</span>
    : view.desk?.count ? <a href="/orchestrator">{view.desk.count} ready · verified ›</a> : view.desk?.watching ? <a className={styles.dim} href="/orchestrator">None verified · {view.desk.watching} on watch ›</a> : <span className={styles.dim}>No idea waiting</span>;
  cards.push({id: 'desk', title: 'Ideas on the Desk', urgency: 'act', calm: !view.desk?.count, ...(view.desk?.asOf ? {asOf: view.desk.asOf, staleAfterS: 60} : {}),
    body: <p className={styles.line} data-testid="desk-waiting">{deskLine}</p>});
  // T-1448: the day's NIFTY plan in every phase; its drawer keeps the status, set time, next levels, contracts and history
  const planBody = view.planCard ? <NiftyPlanCard view={view.planCard} />
    : view.planLoading ? <Loading label="Loading the NIFTY plan" lines={3} />
      : <p className="ui-state" data-testid="nifty-plan-status">No NIFTY plan recorded for this session.</p>;
  // T-2860: before the open the day's plan is not set yet; the market trend and the levels are the Morning brief's
  const briefLink = view.phaseCard?.anchor
    ? <p className={styles.line} data-testid="nifty-plan-brief-link"><a href={`#${view.phaseCard.anchor}`}>Market trend and levels before the open: see the Morning brief ›</a></p> : null;
  cards.push({id: 'niftyplan', title: 'NIFTY plan', urgency: 'watch', body: <div className={styles.planBox} data-reserved-lines="3">{planBody}{briefLink}</div>,
    detail: <><FactTiles tiles={niftyPlanTiles(view.planCard || {}, now)} label="NIFTY plan: figures" testId="nifty-plan-tiles" />
      <h3>Last sessions</h3><PlanHistory history={view.planCard?.history || []} /></>});
  cards.push(
    indexCard('n50', view.nifty, 'NIFTY 50 today', 'NIFTY'),
    indexCard('bank', view.bank, 'Bank NIFTY today', 'BANKNIFTY'),
    {id: 'events', title: 'Events', urgency: 'watch', ...(view.planAsOf ? {asOf: view.planAsOf, staleAfterS: 24 * 3600} : {}),
      ...(view.plan || !view.planError ? {} : {state: 'na', reason: `pre-market plan: ${view.planError}`}),
      body: view.planLoading || !view.events ? <Loading label="Loading the events" lines={2} /> : <EventsBody events={view.events} />},
  );
  // T-2555: the info cards (sectors, biggest moves, the phase card and the heatmap) come after every card above in the
  // page order and their sizes follow the company list and the plan, so they join once those reads have answered
  // (appended after the others, they move nothing that is already drawn)
  if (pending) return finish(cards);
  cards.push(
    {id: 'sectors', title: `Sectors · ${dataIndex}`, urgency: 'info', ...heatAge, body: <SectorBars sectors={view.sectors} frozen={view.frozen} />},
    {id: 'moves', title: `Biggest moves · ${dataIndex}`, urgency: 'info', ...heatAge,
      body: <MoversBody lists={view.moverLists} basis={ui.moversBasis} onBasis={set.moversBasis} onOpen={set.research} frozen={view.frozen} />},
  );
  if (view.phaseCard) cards.push({id: 'phase', title: view.phaseCard.title, urgency: 'info',
    ...(view.phaseCard.asOf ? {asOf: view.phaseCard.asOf, staleAfterS: 24 * 3600} : {}), body: <PhaseCard view={view.phaseCard} />});
  // T-2771: Tomorrow's watchlist (RESEARCH): the picks for the next session from the last close, and the last list's record
  const wl = watchlistView(view.plan?.tomorrow_watchlist, view.watchlistLive);
  // Owner, 7 Nov 2026: the title names the session it is for and the close it comes from; the picks come first; a note
  // about results sits with the results.
  if (wl) cards.push({id: 'watchlist', title: wl.heading, urgency: 'watch', body: <div data-testid="dashboard-watchlist">
    <p className={styles.line}>{wl.label}</p>
    {wl.gap ? <p className={styles.line}>{wl.gap}</p> : null}
    <WatchlistItems items={wl.items} />
    {!wl.results && wl.resultNote ? <p className={styles.line} data-testid="watchlist-result-note">{wl.resultNote}</p> : null}
    {wl.previous && !wl.results ? <p className={styles.line}>{wl.previous}</p> : null}</div>});
  // T-3098: how the last closed list did on its day (its own card: the picks above stay first before the open)
  if (wl?.results) cards.push({id: 'watchlist-results', title: wl.results.title, urgency: 'watch',
    body: <WatchlistResults results={wl.results} previous={wl.previous} note={wl.resultNote} />});
  return finish(cards, true);

  function finish(list, withHeat = false) {
  const where = heatPlacement(cols);
  // the heatmap's age sits in its footer: its head holds the index chooser and order, which must not move when an age arrives
  const heat = {id: 'heat', title: `${picked} heatmap`, urgency: 'info', w: where.w,
      chip: <HeatControls mode={ui.heatMode} onMode={set.heatMode} choices={view.choices} more={view.more} selected={ui.selected} onSelect={set.selected} />,
      body: <HeatBody universe={universe} groups={view.groups} mode={ui.heatMode} onOpen={set.research} frozen={view.frozen} fresh={view.heatFresh} />,
      // T-1076: last-close values carry their session date ("last close · Fri 16 Oct"), not just "close"
      footer: <><span className={styles.footText} title="Price moves only, not a recommendation · never an order"><span data-testid="heat-age" title={view.heatFresh?.title || undefined}>{view.heatFresh?.closed && /^last close/.test(view.heatFresh.text || '')
        ? view.heatFresh.text : heatAge.asOf ? <CardAge {...heatAge} /> : null}</span>{view.heatFresh?.closed || heatAge.asOf ? ' · ' : null}Price moves only, not a recommendation · never an order</span><GlossaryLink /></>};
  const reads = {n50: 'indices', bank: 'indices', niftyplan: 'plan', events: 'plan', phase: 'plan', watchlist: 'plan', 'watchlist-results': 'plan', sectors: 'companies', moves: 'companies', heat: universe.error ? 'companies' : 'catalogue', desk: 'monitor'};
  const shown = (withHeat ? [...list, heat] : list).map(card => withReadFailure(card, view.readFailures?.[reads[card.id]]));
  const ordered = orderedSections('dashboard', pagePhase, shown, card => card.urgency, pageOrder('dashboard', pagePhase));
  // T-1765: beside the wide heatmap every other card is one column wide (each as tall as its content, T-2115)
  return where.narrowSides ? ordered.map(c => (c.id === 'heat' ? c : {...c, w: 1})) : ordered;
  }
}

export function DashboardView({view, ui, set, universe, now, sparks = {}, aiHidden = false, drawPending = true}) {
  // the news KPI opens its stories on the News page (the stories' one home)
  const kpis = dashboardKpis(view).map(k => (k.id === 'news' ? {...k, detail: <p><a href="/news">Stories on your trades and ideas ›</a></p>} : k));
  const phaseId = view.phase?.id;
  const pagePhase = phaseId === 'PREOPEN' || phaseId === 'EARLY' ? 'preopen' : ['CLOSED', 'HOLIDAY', 'WEEKEND'].includes(phaseId) ? 'closed' : 'session';
  // CLS 0: the grid area is reserved and filled once, when the reads that decide which cards exist have answered
  const mainRef = useRef(null);
  const cols = useDrawnGridCols(mainRef);
  // T-2555: the cards that always exist show from the start (titles, loading boxes of their final size); the live page
  // inserts them one frame after it mounts, never in the frame that replaces the placeholder
  const cards = view.cardsPending && !drawPending ? [] : dashboardCards({view, ui, set, universe, sparks, cols, pagePhase, now: now ?? Date.now(), pending: Boolean(view.cardsPending)});
  return (
    <main ref={mainRef} className={`${styles.scope} ${styles.screen}`} data-page="dashboard" data-phase={view.phase.id}>
      <h1 className="ui-sr">Dashboard</h1>
      {/* phone only (inventory DASH-30): jump to a section of the stacked cards */}
      <nav className={styles.phoneTabs} aria-label="Dashboard sections">
        {[['n50', 'Indices'], ['moves', 'Movers'], ['events', 'Events']].map(([id, label]) => (
          <button key={id} type="button" onClick={() => document.querySelector(`[data-card="${id}"]`)?.scrollIntoView({block: 'start'})}>{label}</button>))}
      </nav>
      <PageLayout label="Dashboard" kpis={kpis} cards={cards} drawers={ui.research ? <ResearchDrawer symbol={ui.research}
        item={universe.items.find(i => i.symbol === ui.research)} indexName={universe.name} now={now} onClose={() => set.research('')} aiHidden={aiHidden} /> : null} />
      <p className="ui-sr">{NOT_ADVICE}</p>
    </main>
  );
}

/** Before mount: the same template with every KPI loading (the clock-derived board renders after mount; CLS 0). */
const PLACEHOLDER_KPIS = dashboardKpis({}).map(({id, label}) => ({id, label, value: null, loading: true}));

export default function Dashboard({config}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => { setMounted(true); }, []);
  if (!mounted) {
    return (
      <main className={`${styles.scope} ${styles.screen}`} data-page="dashboard" data-testid="dash-placeholder" aria-busy="true">
        <h1 className="ui-sr">Dashboard</h1>
        <PageLayout label="Dashboard" kpis={PLACEHOLDER_KPIS} cards={[]} />
      </main>
    );
  }
  return <DashboardLive config={config} />;
}

function DashboardLive({config}) {
  const now = useNow() ?? Date.now();
  const [selected, setSelected] = useState('NSE:NIFTY 50');
  const [heatMode, setHeatMode] = useState('sector');
  const [moversBasis, setMoversBasis] = useState('prev');
  const [research, setResearch] = useState('');
  const aiHidden = useAiHidden();   // T-1082: the owner's demo switch
  const [drawPending, setDrawPending] = useState(false);   // T-2555: see DashboardView
  useEffect(() => { const id = requestAnimationFrame(() => setDrawPending(true)); return () => cancelAnimationFrame(id); }, []);

  useEffect(() => {
    setSelected(readPref(INDEX_KEY, 'NSE:NIFTY 50'));
  }, []);

  const phase = phaseAt(config, now);
  const phaseId = phase.id;
  const intervals = dashboardPollIntervals(phaseId);
  const insight = useInsightIndices();
  const catalogue = useIndexCatalogue();
  const universe = useIndexUniverse(selected, intervals.companies);
  const [lastCloseCache, setLastCloseCache] = useState(readLastCloseCache);
  const monitor = useMonitor();
  const plan = usePremarketPlan(true);
  const watchlistLive = useWatchlistLive(plan.data?.tomorrow_watchlist, intervals.companies);
  const newsQuery = useNews(DASHBOARD_NEWS);
  const news = {data: newsQuery.data ?? null, error: newsQuery.error ? newsQuery.error.message || 'unavailable' : ''};

  const observedCloseRows = useMemo(() => CLOSE_CACHE_PHASES.has(phaseId)
    ? closeRowsFor(universe.items, phase.date, true) : [], [phaseId, phase.date, universe.items]);
  useEffect(() => {
    if (!universe.name || !observedCloseRows.length) return;
    const existing = lastCloseCache.indices[universe.name];
    const rows = new Map(existing?.date === phase.date && Array.isArray(existing.items) ? existing.items.map(item => [item.symbol, item]) : []);
    observedCloseRows.forEach(item => rows.set(item.symbol, item));
    const next = {...lastCloseCache, version: 1, indices: {...lastCloseCache.indices,
      [universe.name]: {date: phase.date, items: [...rows.values()]}}};
    try {
      if (JSON.stringify(next) !== JSON.stringify(lastCloseCache)) window.localStorage.setItem(LAST_CLOSE_KEY, JSON.stringify(next));
    } catch { /* last-close cache is a display convenience; live data still renders */ }
    if (JSON.stringify(next) !== JSON.stringify(lastCloseCache)) setLastCloseCache(next);
  }, [lastCloseCache, observedCloseRows, phase.date, universe.name]);

  const ui = {selected, heatMode, moversBasis, research};
  const set = {
    selected: v => { setSelected(v); writePref(INDEX_KEY, v); }, heatMode: setHeatMode, moversBasis: setMoversBasis,
    research: v => setResearch(v || ''),   // T-2120: a tap opens the company details on a phone too
  };
  const liveToday = universe.items.some(item => item.quoteStatus === 'VALID' && istNow(item.quoteTimestamp)?.date === phase.date);
  const cached = lastCloseCache.indices[universe.name];
  const directCloseRows = closeRowsFor(universe.items, phase.closeOf, true);
  const closeSnapshot = phase.closeOf && cached?.date === phase.closeOf && Array.isArray(cached.items) && cached.items.length ? cached
    : phase.closeOf && directCloseRows.length ? {date: phase.closeOf, items: directCloseRows} : null;
  const showLastClose = PRE_PHASES.has(phaseId) && !liveToday && closeSnapshot?.date && closeSnapshot.items.length > 0;
  const displayUniverse = showLastClose ? {
    ...universe,
    error: '',
    items: closeSnapshot.items.map(item => ({...item, quoteStatus: 'LAST_CLOSE'})),
    closeDate: closeSnapshot.date,
  } : universe;
  const view = {...buildView({config, now, insight, universe: displayUniverse, catalogue, monitor, plan, news, ui}), watchlistLive};
  if (showLastClose) view.heatFresh = {...view.heatFresh, stale: false, closed: true,
    text: `last close · ${dayLabel(closeSnapshot.date)}`, title: `Company values from the last session close · ${dayLabel(closeSnapshot.date)}`};
  // T-1412: the day lines load after the page (their own read), drawn into a reserved box, so nothing shifts
  const sparks = useIndexSparks(['NIFTY', 'BANKNIFTY'], LIVE_PHASES.includes(view.phase?.id), view.phase?.date || null);
  return <DashboardView view={view} ui={ui} set={set} universe={displayUniverse} now={now} sparks={sparks} aiHidden={aiHidden} drawPending={drawPending} />;
}

