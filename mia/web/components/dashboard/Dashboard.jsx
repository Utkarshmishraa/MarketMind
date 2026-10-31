'use client';
// T-395 / T-1402 (T-1394 section 6.1) Dashboard, "how is the market moving today, in one look", on the one-layout
// template: a KPI strip (Stocks up / down, Sectors up, NIFTY range today, My day net, News on your stocks, Gap at the
// open), a card grid (NIFTY 50 today, NIFTY BANK today, Breadth, Levels to watch, Sectors, Biggest moves, Market news,
// the index heatmap; the Morning brief before the open and the Evening recap after the close) and the one drawer.
// Index prices, India VIX, session, Kite and open risk are NOT here: the Market & status panel shows them once.
// The index answer is the shell's one /api/market/indices read (hooks/useMarketIndices, no timer of this page).
// Decides nothing: no Approve/Reject, no buy/sell words; the research drawer opens on demand only.
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {LAYOUT} from '@/lib/ui-layout.js';
import {PageLayout, Chip, useDrawer, AgeChip, useAgeNow, useNow, FactTiles} from '@/components/ui';
import {ageOf} from '@/components/ui/KpiStrip';
import {useNews} from '@/hooks/useNews';
import {useQueries} from '@tanstack/react-query';
import {INSIGHT_QUERIES} from '@/hooks/useMarketInsight';
import {CHAIN_INDICES} from '@/lib/option-context';
import {readLearn} from '@/components/shell/teaching';
import {CHAIN_POLL_MS, OptionChainBody, chainColumns} from './OptionChainCard';
import {dashboardPollIntervals, useIndexCatalogue, useIndexUniverse, useInsightIndices} from './useDashboardData';
import {LIVE_PHASES, useIndexSparks} from './IndexSpark';
import styles from './Dashboard.module.css';
import {
  eventsView, freshness, indexName, movers, newestStamp, prevDayRange, PROVIDER,
  sectorStats, isLoading, LOADING, yourDayView, toApprove,
} from './model';
import {breadthView, gapFor} from '@/lib/market-day';
import {moveText} from '@/lib/ui-core/money.js';

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;
import {dayLabel, istNow} from '@/lib/market-calendar';
import {isAfterClose, phaseAt, phaseAuctionNote} from '@/lib/session-phase';
import {orderedSections, pageOrder} from '@/lib/urgency';
import {LAST_SESSION_SOURCE, lastSessionLabel} from '@/lib/last-session';
import {useMonitor, usePremarketPlan} from './useDashboard';
import {dashboardKpis, newsView} from './template';
import {
  BreadthBody, GlossaryBody, HeatBody, HeatControls, IndexToday, LevelsBody, MoversBody, NewsBody, PreOpenBody, SectorBars, sectorLabel, ToApproveBody,
} from './parts';
import PnlContractFigures from '../personal/PnlContractFigures';
import ResearchDrawer from './ResearchDrawer';
import MorningBrief from './MorningBrief';
import {sourceWords} from '@/lib/ui-core/fact-format.js';
import EveningRecap from './EveningRecap';
import NiftyPlanCard, {niftyPlanView, PlanHistory} from './NiftyPlanCard';
import {briefTiles, indexTiles, niftyPlanTiles, recapTiles} from './drawerTiles';

const FAVOURITES = ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100'];
const INDEX_KEY = 'mia.dash.index';
const LAST_CLOSE_KEY = 'mia.dash.last-close.v1';
const PRE_PHASES = new Set(['EARLY', 'PREOPEN']);
const CLOSE_CACHE_PHASES = new Set(['POSTAUCTION', 'CLOSED']);
const CLOSED_PHASES = new Set(['EARLY', 'CLOSED', 'POSTAUCTION', 'HOLIDAY', 'WEEKEND']);
// the news the Dashboard reads: one day, the newest 20 (GET /api/news, hooks/useNews; its own one-minute cadence)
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
export function buildView({config, now, insight, universe, catalogue, monitor, plan, news, ui, chains = [], learn = false}) {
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
  // T-547: until the desk monitor first answers, My day reads "loading…", never UNAVAILABLE
  const yourDay = isLoading(monitor) ? {main: LOADING, sub: 'waiting for the Trade Tracker day summary', loading: true}
    : yourDayView(monitor?.data, monitor?.error);

  const gaps = ['NIFTY', 'BANKNIFTY'].map(s => ({symbol: s, name: indexName({symbol: s}), ...gapFor(indexRows.find(r => r.symbol === s), phase)}));
  const prevRanges = ['NIFTY', 'BANKNIFTY'].map(s => ({symbol: s, name: indexName({symbol: s}), text: prevDayRange(plan?.data, s)}));
  const events = eventsView(plan?.data, plan?.error);
  const moverLists = movers(items, ui.moversBasis, 6, phase);
  const briefMovers = {unavailable: moverLists.unavailable,
    rising: moverLists.rising.map(row => ({...row, displayMove: moveText(row.move)})),
    falling: moverLists.falling.map(row => ({...row, displayMove: moveText(row.move)}))};
  const best = sectors[0], worst = sectors.length > 1 ? sectors[sectors.length - 1] : null;

  return {
    phase, indexRows, indexFresh, nifty, bank, frozen, closed: CLOSED_PHASES.has(phase.id) || isAfterClose(phase.id),
    indexAsOf: indexStamp, indexError: insight?.error || '', indexLoading: !insight?.data && !insight?.error,
    staleSeconds, groups, choices, more, selectable, heatFresh, heatAsOf: heatStamp, heatError: universe?.error || '',
    sectors, breadth, yourDay, monitorAsOf: monitor?.data?.as_of || null, desk: toApprove(monitor?.data, now),
    // which cards exist depends on the monitor (To approve) and the plan (brief / recap): place them once both answered
    cardsPending: isLoading(monitor) || (!plan?.data && !plan?.error) || universe?.status === 'LOADING',
    // T-2322: the four indices' option chains (lib/option-context.js), context only
    chains: chainColumns(chains, {nowMs: now, staleAfterS: staleSeconds}), learn,
    news: newsView(news, monitor?.data), gap: gaps[0], gaps, prevRanges, events,
    showPre: PRE_PHASES.has(phase.id), plan: plan?.data, planError: plan?.error || '', planAsOf: plan?.data?.as_of || null,
    // T-2357: the universe source is often a web address (the NSE indices file): in words, the address only in the tooltip
    dashboardSource: `Dashboard company quotes · ${universe?.source ? sourceWords(universe.source) : 'Kite quote snapshot'}`,
    dashboardAsOf: heatStamp, dashboardStale: heatFresh.stale || Boolean(frozen),
    dashboardLoading: ['LOADING', 'SWITCHING', 'FILLING'].includes(universe?.status),
    moverLists, briefMovers,
    sectorLeaders: best ? [{...best, displayMove: moveText(best.avg)}] : [],
    sectorLaggards: worst ? [{...worst, displayMove: moveText(worst.avg)}] : [],
  };
}

/** My day's drawer: the closed legs' P&L contract (basis of every figure) and the open trades' gross. */
function MyDayDetail({yourDay}) {
  if (yourDay.private) return <div data-testid="dashboard-pnl-contract"><p className="ui-state" data-testid="owner-trades-private">{yourDay.sub}</p></div>;
  return <div data-testid="dashboard-pnl-contract">
    <p>Open trades (gross, before exit charges): {yourDay.openText ?? '—'}</p>
    {yourDay.partsText ? <p data-testid="day-net-parts">{yourDay.partsText}</p> : null}
    {yourDay.m2mText ? <p className="ui-state" data-testid="day-net-m2m">{yourDay.m2mText}</p> : null}
    {yourDay.contractItems?.length ? yourDay.contractItems.map((item, index) => <PnlContractFigures key={item.id || index} items={item} testid="pnl-contract" />)
      : <p className="ui-state">No closed legs today.</p>}
    <p className="ui-state">Trades in full: Trades › Today.</p>
  </div>;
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

// The reading order is order.json's (page + market phase), with two documented layout exceptions:
// - heatmap centred, four columns: Sectors precedes NIFTY 50 so the More card sits below the uncut index card;
// - heatmap not centred (narrow grid, T-1895): Sectors and Biggest moves follow the heatmap's side cards (they read the
//   heatmap's index), so they go after Levels to watch, just before Market news; on two columns NIFTY BANK, Breadth and
//   Levels to watch are drawn and the heatmap's companions are one click away under More (t1643, t1077).
function dashboardPageOrder(phase, cols, centred) {
  const order = pageOrder('dashboard', phase);
  if (!centred) {
    const companions = ['sectors', 'moves'].filter(id => order.includes(id));
    const rest = order.filter(id => !companions.includes(id));
    const at = rest.indexOf('news');
    rest.splice(at < 0 ? rest.length : at, 0, ...companions);
    return rest;
  }
  if (cols !== 4) return order;
  const a = order.indexOf('n50'), b = order.indexOf('sectors');
  if (a < 0 || b < 0) return order;
  [order[a], order[b]] = [order[b], order[a]];
  return order;
}

/**
 * T-1765 (owner 24 Oct: the heatmap "too low and feels like hiding below... keep in center"): where the heatmap goes
 * for a grid of `cols` drawn columns (layout.json dashboardHeat). The template packs cards in reading order, first fit,
 * so the heatmap right after the first card lands at the top of the middle columns; `centred` makes every other card
 * one column wide, since a two-column card cannot sit beside it.
 */
export function heatPlacement(cols) {
  const conf = LAYOUT.dashboardHeat;
  const at = cols ? conf.byCols[String(cols)] : null;
  return at ? {slot: at.slot, w: at.w, colMin: at.colMin, centred: true}
    : {slot: null, w: conf.default.w, colMin: conf.default.colMin, centred: false};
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
 * The cards of this page in reading order (the template places them, each as tall as its content).
 * With the heatmap centred (heatPlacement(cols)) the side cards follow CENTRED_ORDER and the heatmap is the second card.
 */
export function dashboardCards({view, ui, set, universe, sparks = {}, cols = null, pagePhase = 'session', now = Date.now()}) {
  const {phase} = view;
  const stale = view.staleSeconds ?? undefined;
  const closed = view.closed;
  const indexAge = row => (row?.timestamp ? {asOf: row.timestamp, staleAfterS: stale, closed} : {});
  const heatAge = view.dashboardAsOf ? {asOf: view.dashboardAsOf, staleAfterS: stale, closed: closed || Boolean(view.frozen)} : {};
  // T-1328: the heatmap heading is the index just picked; the Sectors and Biggest moves cards name the index their
  // figures come from, and say which one is loading while the previous list is still shown
  const picked = String(ui.selected || '').replace(/^NSE:/, '') || universe.name || 'Index';
  const dataIndex = universe.status === 'SWITCHING' ? `${universe.name} (loading ${universe.switchingTo})` : universe.name || 'index';
  // T-584: until the shell's first index answer arrives the index cards say they are reading, never "not in the feed"
  const reading = <p className="ui-state" role="status" aria-label="Loading indices">Reading the index feed…</p>;
  // the reading skeleton of an index day card has the final lines (IndexToday reading), so the card keeps its height
  // when the answer lands (it jumped 141 -> 290 px at 1366, t552 T-584)
  const indexCard = (id, row, title) => {
    if (!row && view.indexLoading) return {id, title, body: <IndexToday reading phase={phase} />};
    const can = Boolean(row?.provider) && view.selectable.has(row.provider);
    return {id, title, ...indexAge(row), ...(row ? {} : {state: 'na', reason: view.indexError || 'not in the index feed'}),
      body: <IndexToday row={row} phase={phase} spark={row ? sparks[row.symbol] : undefined} can={can} selected={can && row.provider === ui.selected} onSelect={set.selected} />,
      // T-1943: the drawer shows the day's figures as KPI tiles (the card keeps the day line and range bar)
      detail: <><FactTiles tiles={indexTiles(row, now)} label={`${title}: figures`} testId="index-tiles" /><p className="ui-state">The live price is in the Market panel on the right.</p></>};
  };
  const cards = [];
  if (view.showPre && view.plan?.morning_brief) {
    cards.push({id: 'brief', title: 'Morning brief', w: 2, ...(view.planAsOf ? {asOf: view.planAsOf, staleAfterS: 900} : {}),
      body: <MorningBrief plan={view.plan} leaders={view.sectorLeaders} laggards={view.sectorLaggards} movers={view.briefMovers}
        source={view.dashboardSource} asOf={view.dashboardAsOf} stale={view.dashboardStale} loading={view.dashboardLoading} error={view.planError} />,
      detail: <FactTiles tiles={briefTiles(view.plan, now)} label="Morning brief: figures" testId="brief-tiles" />});
  } else if (view.showPre) {
    cards.push({id: 'pre', title: 'Before you trade', body: <PreOpenBody phaseId={phase.id} gaps={view.gaps} />});
  }
  // T-1448: the day's NIFTY plan in every phase (the brief leaves at the open, the 09:30 plan row lapses at 15:40). Its
  // own UNAVAILABLE states come from the service; a failed plan read is already the Levels to watch card's state line.
  if (view.plan?.session_plan) {
    // T-1944: before the open the Morning brief is the one home of the market bias; the plan keeps its NIFTY levels
    cards.push({id: 'niftyplan', title: 'NIFTY plan · today', body: <NiftyPlanCard sessionPlan={view.plan.session_plan} briefShown={Boolean(view.showPre && view.plan?.morning_brief)} />,
      detail: <><FactTiles tiles={niftyPlanTiles(niftyPlanView(view.plan.session_plan, now), now)} label="NIFTY plan: figures" testId="nifty-plan-tiles" />
        <h3>Last sessions</h3><PlanHistory history={niftyPlanView(view.plan.session_plan, now).history} /></>});
  }
  if (view.plan?.evening_recap?.visible) cards.push({id: 'recap', title: 'Evening recap', w: 2, body: <EveningRecap plan={view.plan} />,
    detail: <FactTiles tiles={recapTiles(view.plan.evening_recap, now)} label="Evening recap: figures" testId="recap-tiles" />});
  const where = heatPlacement(cols);
  cards.push(
    indexCard('n50', view.nifty, 'NIFTY 50 today'),
    indexCard('bank', view.bank, 'NIFTY BANK today'),
    {id: 'breadth', title: 'Breadth', ...indexAge(view.nifty), body: view.indexLoading ? reading : <BreadthBody breadth={view.breadth} frozen={view.frozen} />},
    // T-2322 (folds T-995): PCR, walls and max pain of every index chain side by side; each column carries its own time
    {id: 'oichain', title: 'Option chain · all indices', body: <OptionChainBody columns={view.chains || []} learn={Boolean(view.learn)} />},
    {id: 'plan', title: 'Levels to watch', ...(view.planAsOf ? {asOf: view.planAsOf, staleAfterS: 24 * 3600} : {}),
      ...(view.plan || !view.planError ? {} : {state: 'na', reason: `pre-market plan: ${view.planError}`}),
      body: <LevelsBody prevRanges={view.prevRanges} events={view.events} />},
    {id: 'sectors', title: `Sectors · ${dataIndex}`, ...heatAge, body: <SectorBars sectors={view.sectors} frozen={view.frozen} />},
    {id: 'moves', title: `Biggest moves · ${dataIndex}`, ...heatAge,
      body: <MoversBody lists={view.moverLists} basis={ui.moversBasis} onBasis={set.moversBasis} onOpen={set.research} frozen={view.frozen} />},
    {id: 'news', title: 'Market news', ...(view.news.asOf ? {asOf: view.news.asOf, staleAfterS: 900} : {}),
      chip: view.news.about.length ? <Chip tone="dec">{view.news.about.length} about your stocks</Chip> : null,
      body: <NewsBody news={view.news} mine={view.news.symbols} />, detail: <NewsBody news={view.news} limit={20} mine={view.news.symbols} />},
  );
  // the heatmap's age sits in its footer: its head holds the index chooser and order, which must not move when an age arrives
  const heat = {id: 'heat', title: `${picked} heatmap`, urgency: 'info', w: where.w,
      chip: <HeatControls mode={ui.heatMode} onMode={set.heatMode} choices={view.choices} more={view.more} selected={ui.selected} onSelect={set.selected} />,
      body: <HeatBody universe={universe} groups={view.groups} mode={ui.heatMode} onOpen={set.research} frozen={view.frozen} fresh={view.heatFresh} colMin={where.colMin} />,
      // T-1076: last-close values carry their session date ("last close · Fri 16 Oct"), not just "close"
      footer: <><span className={styles.footText} title="Price moves only, not a recommendation · never an order"><span data-testid="heat-age" title={view.heatFresh?.title || undefined}>{view.heatFresh?.closed && /^last close/.test(view.heatFresh.text || '')
        ? view.heatFresh.text : heatAge.asOf ? <CardAge {...heatAge} /> : null}</span>{view.heatFresh?.closed || heatAge.asOf ? ' · ' : null}Price moves only, not a recommendation · never an order</span><GlossaryLink /></>};
  // a card that is empty for the whole session is not shown (spec 3.3): To approve only while ideas wait on the Desk
  if (view.desk?.top?.length) cards.push({id: 'approve', title: 'To approve on the Desk', ...(view.desk.asOf ? {asOf: view.desk.asOf, staleAfterS: 60} : {}),
    body: <ToApproveBody desk={view.desk} />, footer: <a href="/orchestrator">Open the desk</a>});
  const pageCards = cards.map(card => ({...card,
    urgency: card.id === 'approve' ? 'act' : card.id === 'pre' ? 'watch' : 'info'}));
  const order = dashboardPageOrder(pagePhase, cols, where.slot !== null);
  if (where.slot === null) return orderedSections('dashboard', pagePhase, [...pageCards, heat], card => card.urgency, order);
  // T-1765: beside the centred heatmap the side cards follow order.json, one column wide (each as tall as its content, T-2115)
  const side = orderedSections('dashboard', pagePhase, pageCards, card => card.urgency, order).map(c => ({...c, w: 1}));
  return [...side.slice(0, where.slot), heat, ...side.slice(where.slot)];
}

export function DashboardView({view, ui, set, universe, now, sparks = {}}) {
  const kpis = dashboardKpis(view).map(k => (k.id === 'day' ? {...k, detail: <MyDayDetail yourDay={view.yourDay} />} : k));
  const phaseId = view.phase?.id;
  const pagePhase = phaseId === 'PREOPEN' || phaseId === 'EARLY' ? 'preopen' : ['CLOSED', 'HOLIDAY', 'WEEKEND'].includes(phaseId) ? 'closed' : 'session';
  // CLS 0: the grid area is reserved and filled once, when the reads that decide which cards exist have answered
  const mainRef = useRef(null);
  const cols = useDrawnGridCols(mainRef);
  const cards = view.cardsPending ? [] : dashboardCards({view, ui, set, universe, sparks, cols, pagePhase, now: now ?? Date.now()});
  return (
    <main ref={mainRef} className={`${styles.scope} ${styles.screen}`} data-page="dashboard" data-phase={view.phase.id}>
      <h1 className="ui-sr">Dashboard</h1>
      {/* phone only (inventory DASH-30): jump to a section of the stacked cards */}
      <nav className={styles.phoneTabs} aria-label="Dashboard sections">
        {[['n50', 'Indices'], ['moves', 'Movers'], ['approve', 'Desk']].map(([id, label]) => (
          <button key={id} type="button" onClick={() => document.querySelector(`[data-card="${id}"]`)?.scrollIntoView({block: 'start'})}>{label}</button>))}
      </nav>
      <PageLayout label="Dashboard" kpis={kpis} cards={cards} drawers={ui.research ? <ResearchDrawer symbol={ui.research}
        item={universe.items.find(i => i.symbol === ui.research)} indexName={universe.name} now={now} onClose={() => set.research('')} /> : null} />
      <p className="ui-sr">{NOT_ADVICE}</p>
    </main>
  );
}

/** Before mount: the same template with every KPI loading (the clock-derived board renders after mount; CLS 0). */
const PLACEHOLDER_KPIS = ['Stocks up / down', 'Sectors up', 'NIFTY range today', 'My day, net', 'News on your stocks', 'Gap at the open']
  .map((label, i) => ({id: ['stocks', 'sectors', 'range', 'day', 'news', 'gap'][i], label, value: null, loading: true}));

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
  const newsQuery = useNews(DASHBOARD_NEWS);
  // T-2322: the four index chains through the Insight relay key the chart reads, once a minute here
  const chainReads = useQueries({queries: CHAIN_INDICES.map(s => INSIGHT_QUERIES.oi(s, {intervalMs: CHAIN_POLL_MS}))});
  const chains = chainReads.map(q => ({data: q.data ?? null, error: q.error ? q.error.message || 'unavailable' : '', loading: q.isLoading}));
  const [learn, setLearn] = useState(false);   // the shell's Learn mode (header ? menu), read once on mount
  useEffect(() => setLearn(readLearn()), []);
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
  const view = buildView({config, now, insight, universe: displayUniverse, catalogue, monitor, plan, news, ui, chains, learn});
  if (showLastClose) view.heatFresh = {...view.heatFresh, stale: false, closed: true,
    text: `last close · ${dayLabel(closeSnapshot.date)}`, title: `Company values from the last session close · ${dayLabel(closeSnapshot.date)}`};
  // T-1412: the day lines load after the page (their own read), drawn into a reserved box, so nothing shifts
  const sparks = useIndexSparks(['NIFTY', 'BANKNIFTY'], LIVE_PHASES.includes(view.phase?.id));
  return <DashboardView view={view} ui={ui} set={set} universe={displayUniverse} now={now} sparks={sparks} />;
}

