'use client';
// T-395 / T-1402 / T-2507 (design 8.2) Dashboard, "how is the market moving today, and what is the plan?", on the
// one-layout template: a KPI strip (Opening gap, Market trend, Stocks up / down, Sectors up, Next event, News on your
// trades), then (T-3799, owner 17 Nov 2026) the index block: the one index switcher with everything it drives beside it
// (the chosen index's day chart, biggest moves, sectors and heatmap), then the market-wide cards in urgency order (act:
// Trade ideas; watch: Every index, Events; info: the phase card: Morning brief / Yesterday's result / Evening recap, the
// watchlist, your Kite alerts) and the one drawer. Index prices, India VIX, session, Kite, open risk and the day net are NOT here: the header strip
// and Trades show them once; option positions are the Options page's and the stories the News page's.
// The index answer is the shell's one /api/market/indices read (hooks/useMarketIndices, no timer of this page).
// Decides nothing: no Approve/Reject, no buy/sell words; the research drawer opens on demand only.
import {useEffect, useMemo, useState} from 'react';
import {PageLayout, Chip, useDrawer, AgeChip, useAgeNow, useNow, DetailPanel, ReadError, Loading, ChoiceChips, FactRows, markUpdating} from '@/components/ui';
import {INDEX_ROOTS, NOT_RECORDED, everyIndex, indexEntry} from '@/lib/indices';
import {PanelCard, useGridCols} from '@/components/ui/CardGrid';
import {gridColsFor, spanLimit} from '@/lib/ui-core/breakpoint';
import {LAYOUT} from '@/lib/ui-layout.js';
import IndexSpark from './IndexSpark';
import {ALL, HOME_INDEX_DEFAULT, heatProvider, homeIndexChoices, indexLinks, knownIndex, readHomeIndex, resolveHomeIndex, searchWithIndex, writeHomeIndex} from './home-index';
import {lastGoodText} from '@/lib/read-failure';
import {ageOf} from '@/components/ui/KpiStrip';
import {useNews} from '@/hooks/useNews';
import {dashboardPollIntervals, useIndexCatalogue, useIndexUniverse, useInsightIndices, useDayType, useSectorMap, useWatchlistLive} from './useDashboardData';
import {LIVE_PHASES, useIndexSparks} from './IndexSpark';
import styles from './Dashboard.module.css';
import {
  deskWaiting, eventsView, everyIndexRows, freshness, indexBreadth, laneStates, marketTrend, movers, newestStamp, prevDayRange, providerOf,
  sectorStats, isLoading,
} from './model';
import {breadthView, closedUntil, gapFor} from '@/lib/market-day';

import {dayLabel, hmText, istNow, nearestSession} from '@/lib/market-calendar';
import {isAfterClose, phaseAt, phaseAuctionNote} from '@/lib/session-phase';
import {orderedSections, pageOrder} from '@/lib/urgency';
import {LAST_SESSION_SOURCE, lastSessionLabel} from '@/lib/last-session';
import {useMonitor, usePremarketPlan} from './useDashboard';
import {dashboardKpis, newsView} from './template';
import {EventsBody, GlossaryBody, HeatBody, HeatControls, IndexToday, MoversBody, SectorBars, sectorLabel} from './parts';
import ResearchDrawer from './ResearchDrawer';
import PhaseCard, {phaseCardView} from './PhaseCard';
import {deskCard, watchlistCards} from './pickCards';
import {nowCard} from './NowCard';
import WhatChanged from '@/components/changes/WhatChanged';
import Brief, {briefTitle} from '@/components/changes/Brief';
import {heatFocus, useHeatFocus} from './heatFocus';
import {indexTiles} from './drawerTiles';
import KiteAlerts from './KiteAlerts';
import GlanceRows from '@/components/ui/GlanceRows';
import MoodLine from '@/components/mood/MoodLine';
import {useOwnerTradesAccess} from '@/lib/use-shell-status';
import {useOpportunities} from '@/components/opportunities/useOpportunities';
import {useOpenTradeRows} from '@/hooks/useTradesView';
import {noStopAtKite} from '@/components/trades/OpenFacts';

const LAST_CLOSE_KEY = 'mia.dash.last-close.v1';
const FOCUS_INDEX = 'NSE:NIFTY 500';   // the sector map of every pick (the heatmap's own member list)
const PRE_PHASES = new Set(['EARLY', 'PREOPEN']);
const CLOSE_CACHE_PHASES = new Set(['POSTAUCTION', 'CLOSED']);
const CLOSED_PHASES = new Set(['EARLY', 'CLOSED', 'POSTAUCTION', 'HOLIDAY', 'WEEKEND']);
// the news the Dashboard counts: one day, the newest 20 (GET /api/news, hooks/useNews; its own one-minute cadence)
export const DASHBOARD_NEWS = Object.freeze({windowHours: 24, limit: 20});
export const NOT_ADVICE = 'Decision support only · not advice · MarketMind places no orders';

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

const storage = () => { try { return window.localStorage; } catch { return null; } };

/** Pure: everything the page shows, from the raw endpoint bodies, the config and the clock. */
export function buildView({config, now, insight, universe, catalogue, monitor, plan, news, ui, ideasPrivate = false}) {
  const phase = phaseAt(config, now);
  const staleSeconds = config?.staleSeconds ?? null;
  // T-3660: the option indices (indices) and every other recorded index (other_indices, market-data)
  const indexRows = [...(insight?.data?.indices || []), ...(insight?.data?.other_indices || [])].map(r => {
    const previous = r.last_session;
    // T-1086: pre-open, and off-market rows the market-data service built from the last session (KITE_LAST_SESSION,
    // no live Kite read), show that session's close and move, labelled with its day; never as live
    const usePrevious = (['EARLY', 'PREOPEN'].includes(phase.id) || r.source === LAST_SESSION_SOURCE) && previous
      && Number.isFinite(Number(previous.close)) && Number.isFinite(Number(previous.change))
      && Number.isFinite(Number(previous.change_pct)) && Number.isFinite(Number(previous.previous_close));
    return {...r, ...(usePrevious ? {last: previous.close, change: previous.change,
      percent_change: previous.change_pct, previous_close: previous.previous_close,
      move_label: lastSessionLabel(previous.date)} : {}),
    provider: providerOf(r.symbol)};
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
  // T-3799: an index of one sector (NIFTY FIN SERVICE, BANKNIFTY) keeps its sector name in both orders: the map's head
  // line then stands for the Sectors card (the two orders draw the same tiles)
  const oneSector = new Set(items.map(i => i.sector)).size === 1;
  if (ui.heatMode === 'move' && !oneSector) groups = [{name: '', items: [...items].sort(byMove)}];
  else {
    const map = new Map();
    items.forEach(i => { if (!map.has(i.sector)) map.set(i.sector, []); map.get(i.sector).push(i); });
    groups = [...map.entries()].map(([name, rows]) => ({name, items: rows.sort(byMove), avg: sectors.find(s => s.name === name)?.avg}))
      .sort((a, b) => (order.get(a.name) ?? 999) - (order.get(b.name) ?? 999));
  }

  const verified = (catalogue?.rows || []).filter(r => r.has_members === true);
  const selectable = new Set(verified.map(r => r.provider_symbol));
  // owner 16 Nov 2026: the heatmap shows the page's chosen index; an index with no recorded member list says so
  const heatRecorded = !(catalogue?.rows || []).length || selectable.has(ui.selected);

  const nifty = indexRows.find(r => r.symbol === 'NIFTY') || null;
  // T-3799: the page's chosen index ("All" shows NIFTY 50's day) and its served row, for the index block's chart card
  const chosen = indexEntry(ui.index === ALL ? HOME_INDEX_DEFAULT : ui.index) || indexEntry(HOME_INDEX_DEFAULT);
  const chosenRow = everyIndex(indexRows).find(e => e.index.symbol === chosen.symbol)?.row || null;
  // T-3901 (owner 17 Nov 2026: Midcap NIFTY chosen, the tile said NIFTY 50's "36 / 14 of 50"): the up / down count is
  // the chosen index's own (its companies' live quotes) once its list is in; otherwise the feed's NIFTY 50 count, named so
  const ownList = Boolean(ui.index) && ![ALL, HOME_INDEX_DEFAULT].includes(ui.index) && universe?.name === String(ui.selected || '').replace(/^NSE:/, '')
    && !['LOADING', 'SWITCHING'].includes(universe?.status) && items.length > 0;
  const breadth = ownList ? {...indexBreadth(items), who: chosen.label} : {...breadthView(insight), who: indexEntry(HOME_INDEX_DEFAULT).label};
  // the sectors tile names the list its sectors come from; an index with no list says so (never another index's sectors)
  const sectorsOf = {who: indexDisplayName(universe?.name) || '', missing: heatRecorded === false || universe?.status === 'UNSUPPORTED'
    ? `${ui.index === ALL ? 'NIFTY 500' : chosen.label} has no company list recorded` : ''};
  // T-3799: the schedule's open time in words, for the lines that start at the open (never a coded time)
  const opensAt = Number.isFinite(phase?.times?.open) ? hmText(phase.times.open) : null;
  const prevRanges = Object.fromEntries(INDEX_ROOTS.map(sym => [sym, prevDayRange(plan?.data, sym)]));
  const moverLists = movers(items, ui.moversBasis, 6, phase);
  // T-3383: a tester's screen reads no idea (the monitor and the plan are owner-only): their cards are left out, never loading
  const planLoading = !ideasPrivate && !plan?.data && !plan?.error;

  return {
    phase, opensAt, gift: insight?.data?.gift_nifty || null,
    everyIndex: everyIndexRows(indexRows, {plan: plan?.data, lanes: laneStates(monitor?.data), chosen: ui.index, opensAt}), indexRows, indexFresh, nifty, chosen, chosenRow, frozen, closed: CLOSED_PHASES.has(phase.id) || isAfterClose(phase.id),
    indexAsOf: indexStamp, indexError: insight?.error || '', indexLoading: !insight?.data && !insight?.error,
    staleSeconds, groups, selectable, heatRecorded, heatFresh, heatAsOf: heatStamp, heatError: universe?.error || '',
    sectors, sectorsOf, breadth, desk: deskWaiting(monitor?.data),
    // which cards exist depends on the monitor (Trade ideas) and the plan (phase card): place them once both answered.
    // T-4056: never the company list: an index choice changes no card of the page (its cards say loading in place)
    cardsPending: (!ideasPrivate && isLoading(monitor)) || planLoading, ideasPrivate,
    news: newsView(news, monitor?.data), gap: gapFor(nifty, phase), closedUntil: closedUntil(config, phase), prevRanges,
    events: eventsView(plan?.data, plan?.error, phase, phase.next || (isAfterClose(phase.id) ? nearestSession(config?.schedule, phase.date, 1) : null)), trend: marketTrend(plan?.data, now, ui.index && ui.index !== ALL ? chosen : null),
    phaseCard: phaseCardView(phase, plan?.data || (plan?.error || ideasPrivate ? {} : null), insight?.data?.gift_nifty),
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
  // T-2558: the one failed-read face (components/ui/ReadError, lib/read-failure.ts), shared with the Desk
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

/** T-3799: the ids of the index block's cards (drawn beside the index switcher, never in the grid). */
export const INDEX_BLOCK = Object.freeze(['index-today', 'moves', 'sectors', 'heat']);
const READS = {'index-today': 'indices', 'every-index': 'indices', events: 'plan', phase: 'plan', watchlist: 'plan', provisional: 'plan',
  'watchlist-results': 'plan', sectors: 'companies', moves: 'companies', desk: 'monitor'};

/**
 * T-3799 (owner 17 Nov 2026: "user has to select the index at top then scroll to the bottom to see the heatmap"): the
 * index block, everything the page's one index choice drives, in its reading order: the chosen index's day (chart, range,
 * levels), its biggest moves, its sectors (only with more than one: an index of one sector says it in the map's head) and
 * its heatmap. The page draws them beside the switcher (IndexBlock), above the market-wide cards.
 */
export function indexBlockCards({view, ui, set, universe, sparks = {}, now = Date.now()}) {
  const {phase} = view;
  const stale = view.staleSeconds ?? undefined;
  const closed = view.closed;
  const heatAge = view.dashboardAsOf ? {asOf: view.dashboardAsOf, staleAfterS: stale, closed: closed || Boolean(view.frozen)} : {};
  // T-1328: the heatmap heading is the index just picked; the Sectors and Biggest moves cards name the index their
  // figures come from, and say which one is loading while the previous list is still shown
  // T-3799 (owner 17 Nov 2026: "BSE:SNSX50" in the titles): every index is named by the one list's display name
  const picked = indexDisplayName(ui.selected) || indexDisplayName(universe.name) || 'Index';
  // T-4056: while another index is read the cards keep the shown list's name; their Updating chip names the one read
  const dataIndex = indexDisplayName(universe.name) || 'index';
  const index = view.chosen || indexEntry(HOME_INDEX_DEFAULT);
  const row = view.chosenRow || null;
  const prev = view.prevRanges?.[index.symbol] || null;
  // T-3799 (owner 17 Nov 2026): before the open the card shows the last session, and its title says so
  const title = row?.move_label ? `${index.label} · ${row.move_label}` : `${index.label} today`;
  // the reading skeleton of an index day card has the final lines (IndexToday reading), so the card keeps its height
  // when the answer lands (it jumped 141 -> 290 px at 1366, t552 T-584)
  const today = !row && view.indexLoading ? {id: 'index-today', title, urgency: 'watch', body: <IndexToday reading phase={phase} />}
    : {id: 'index-today', title, urgency: 'watch', ...(row?.timestamp ? {asOf: row.timestamp, staleAfterS: stale, closed} : {}),
      ...(row ? {} : {state: 'na', reason: view.indexError || `${index.label}: ${NOT_RECORDED} in the index feed`}),
      footer: <MoodLine symbol={index.symbol} />,   // T-3747: the index's market mood in one line (information only)
      body: <IndexToday row={row} phase={phase} spark={row ? sparks[index.symbol] : undefined} prev={prev} can={false} />,
      // T-1943: the drawer shows the day's figures as KPI tiles (the card keeps the day line and range bar)
      detail: <DetailPanel tiles={indexTiles(row, now, prev)} label={`${title}: figures`} testId="index-tiles"
        why="Today's range against yesterday's high and low: a move past either is a level traders watch."
        rows={row ? [{label: 'Source', value: 'Kite index quote (market-data service)'}, {label: 'Day range', value: 'Day high minus day low'}] : []} />};
  // before the company list is modelled the company cards hold their places with a loading line (T-2555); the heatmap
  // itself says which companies are still loading
  const pending = !view.moverLists || !view.groups || !view.heatFresh;
  // T-4056 (owner 17 Nov 2026: "on home select each indices tab and check how ui flickers because cards show and hide"):
  // every index with a company list draws the same cards in the same places (INDEX_BLOCK); an index of one sector keeps
  // its Sectors card, which names the one sector; while a picked index's companies are read the last list stays, under
  // its own name, each company card marked Updating (lib/held-choice.ts)
  const noList = view.heatRecorded === false || universe.status === 'UNSUPPORTED'
    || (!pending && !universe.items?.length && !['LOADING', 'SWITCHING', 'DEGRADED', 'UNAVAILABLE'].includes(universe.status));
  const updating = !noList && universe.status === 'SWITCHING' ? `Reading ${indexDisplayName(universe.switchingTo)}` : '';
  const sectors = view.sectors || [];
  // T-4162 (live 19 Nov 2026: under Midcap NIFTY, SENSEX, BANKEX, NIFTY FPI 150 and SENSEX 50 three near-empty cards each
  // said "<index> has no company list recorded yet"): an index with no company list says it once, in one card in the
  // map's place (the block keeps its three columns: the day card, Events, this line); its Biggest moves and Sectors
  // cards are not drawn
  const named = ui.index === ALL ? picked : index.label;
  // T-4056 (reopened live 19 Nov: the list drew 11 / 9 cards by chip): the same cards in the same order for every choice;
  // an index with no company list says it once, in the map's card; Biggest moves and Sectors keep their places with a
  // short line (they are never drawn as full cards, `na` cards are one line tall)
  const needsList = {state: 'na', urgency: 'info', reason: 'Needs a company list'};
  const cards = noList ? [today, {id: 'moves', title: 'Biggest moves', ...needsList}, {id: 'sectors', title: 'Sectors', ...needsList},
    {id: 'heat', title: `${named} companies`, urgency: 'info', state: 'na', reason: noListReason(named)}]
    : [today,
      markUpdating({id: 'moves', title: `Biggest moves · ${dataIndex}`, urgency: 'info', ...heatAge,
        body: pending ? <Loading label="Reading the company prices" lines={3} />
          : <MoversBody lists={view.moverLists} basis={ui.moversBasis} onBasis={set.moversBasis} onOpen={set.research} frozen={view.frozen} />}, updating, updating),
      markUpdating({id: 'sectors', title: `Sectors · ${dataIndex}`, urgency: 'info', ...heatAge,
        body: pending || !sectors.length ? <Loading label="Reading the company prices" lines={3} />
          : sectors.length > 1 ? <SectorBars sectors={sectors} frozen={view.frozen} />
            : <p className="ui-state" data-testid="one-sector">{`Every ${dataIndex} company is in one sector: ${sectors[0].label}.`}</p>}, updating, updating),
      // the heatmap's age sits in its footer: its head holds the order, which must not move when an age arrives
      markUpdating({id: 'heat', title: `${picked} heatmap`, urgency: 'info', chip: <HeatControls mode={ui.heatMode} onMode={set.heatMode} />,
        body: pending ? <Loading label="Reading the company prices" lines={4} />
          : <HeatBody universe={universe} groups={view.groups} mode={ui.heatMode} onOpen={set.research} frozen={view.frozen} fresh={view.heatFresh} focus={heatFocus(view.groups, ui.focus)} compact />,
        // T-1076: last-close values carry their session date ("last close · Fri 16 Oct"), not just "close"
        footer: <><span className={styles.footText} title="Price moves only, not a recommendation · never an order"><span data-testid="heat-age" title={view.heatFresh?.title || undefined}>{view.heatFresh?.closed && /^last close/.test(view.heatFresh.text || '')
          ? view.heatFresh.text : heatAge.asOf ? <CardAge {...heatAge} /> : null}</span>{view.heatFresh?.closed || heatAge.asOf ? ' · ' : null}Price moves only, not a recommendation · never an order</span><GlossaryLink /></>}, updating, updating)];
  // T-3799 (owner 17 Nov 2026, "split these cards and use the space"): with the moves and sectors in two short columns
  // the block's middle column has room, so Events (the next card to read: what is scheduled today) moves up beside the
  // sectors, and the three columns end at about the same height; the grid below no longer draws it
  if (!view.ideasPrivate) cards.push(eventsCard(view));
  const reads = {...READS, heat: universe.error ? 'companies' : 'catalogue'};
  return cards.map(card => withReadFailure(card, view.readFailures?.[reads[card.id]]));
}

/** T-4162: the one line Home says, once, for an index with no recorded company list: what is missing (the KPI tile's
 *  words) and what that leaves out. */
export const noListReason = name => `${name} has no company list recorded yet, so it has no heatmap, biggest moves or sectors`;

/** The Events card (today's, and the next session's once the market has closed), wherever the page places it. */
export function eventsCard(view) {
  return {id: 'events', title: 'Events', urgency: 'watch', ...(view.planAsOf ? {asOf: view.planAsOf, staleAfterS: 24 * 3600} : {}),
    ...(view.plan || !view.planError ? {} : {state: 'na', reason: `pre-market plan: ${view.planError}`}),
    body: view.planLoading || !view.events ? <Loading label="Loading the events" lines={2} /> : <EventsBody events={view.events} />};
}

/** The open positions Kite holds no exit trigger for (T-4391); an expired leg has nothing left to protect. */
export function noGttPositionRows(rows = []) {
  return (Array.isArray(rows) ? rows : []).filter(row => !row?.expired && noStopAtKite(row?.file?.gtt));
}

export function NoGttHomeWarning({rows}) {
  const flagged = noGttPositionRows(rows);
  if (!flagged.length) return null;
  const names = flagged.map(row => row.name || row.symbol || 'Open position');
  return <div data-testid="home-no-gtt-warning" data-count={flagged.length}>
    <p className="ui-state" data-tone="act"><b>No GTT at Kite for {flagged.length} open {flagged.length === 1 ? 'position' : 'positions'}.</b>{' '}
      The stop shown in MarketMind is watched here; this app places no order.</p>
    <ul aria-label="Positions without a Kite GTT">{names.map((name, i) => <li key={`${name}-${i}`}>{name}</li>)}</ul>
    <a href="/trades">Review open positions in Trades ›</a>
  </div>;
}

/**
 * The market-wide cards of this page in reading order (the template places them, each as tall as its content): design
 * 8.2 urgency, act now (Trade ideas), then watch (Every index, Events), then info (the phase card, the watchlist, your
 * Kite alerts), each level in order.json's phase order. The chosen index's own cards are the index block above them.
 */
export function dashboardCards({view, ui, set, sparks = {}, pagePhase = 'session', now = Date.now(), pending = false}) {
  const stale = view.staleSeconds ?? undefined;
  const closed = view.closed;
  const indexAge = row => (row?.timestamp ? {asOf: row.timestamp, staleAfterS: stale, closed} : {});
  // T-2555 (owner 1 Nov): Trade ideas and the NIFTY plan are always on the page, in their final places
  const cards = view.ideasPrivate ? [] : [deskCard(view)];
  if (view.ownerKite && view.noGttRows?.length) cards.push({id: 'no-gtt', title: 'Check your stop', urgency: 'act',
    body: <NoGttHomeWarning rows={view.noGttRows} />});
  cards.push(
    // T-3660 (owner 16 Nov 2026): every recorded index, one glance row each; no price yet = "not recorded"
    // spec row H9: each index's day change, against yesterday's high / low and today's range, and the lane's state;
    // the page's chosen index expanded first, the rest compact. T-3799: each row draws its day line (all 9 indices)
    {id: 'every-index', title: 'Every index', urgency: 'watch', ...(view.indexAsOf ? indexAge({timestamp: view.indexAsOf}) : {}),
      body: view.indexLoading ? <Loading label="Reading the index prices" lines={3} /> : <EveryIndexBody rows={view.everyIndex} chosen={ui.index} sparks={sparks} />},
  );
  if (!view.ideasPrivate) cards.push(eventsCard(view));
  // T-2555: the info cards (the phase card, the watchlist) come after every card above in the page order and their sizes
  // follow the plan, so they join once those reads have answered (appended after the others, they move nothing drawn)
  if (pending) return finish(cards);
  // T-3759: the Now card (the questions of this hour of the session) is built from the plan, the GIFT NIFTY read and the
  // index quote, so it joins once those have answered, like the info cards (nothing drawn moves)
  const nowStrip = nowCard(view);
  if (nowStrip) cards.push(nowStrip);
  // T-3755 / T-3750 (the owner's cards, each with its own read): what changed for your positions, the names you watch and the
  // market, and the brief of the hour (before the open; after the close once the market has closed). Both experimental.
  if (view.ownerKite) {
    cards.push({id: 'changes', title: 'What changed', urgency: 'watch', chip: <Chip tone="info">Experimental</Chip>, body: <WhatChanged now={now} />});
    const kind = pagePhase === 'closed' ? 'aftermarket' : 'premarket';
    cards.push({id: 'brief', title: briefTitle(kind), urgency: 'info', chip: <Chip tone="info">Experimental</Chip>, body: <Brief kind={kind} />});
  }
  // UI WP-2 (spec H14): off-market the evening recap leads the watch cards (then the watchlist, how it did, events, the
  // indices: core/config/ui/order.json dashboard.closed)
  if (view.phaseCard) cards.push({id: 'phase', title: view.phaseCard.title, urgency: pagePhase === 'closed' ? 'watch' : 'info',
    ...(view.phaseCard.asOf ? {asOf: view.phaseCard.asOf, staleAfterS: 24 * 3600} : {}), body: <PhaseCard view={view.phaseCard} />,
    // owner 16 Nov 2026 (one index choice): the market plan's recap is NIFTY 50 and the market as a whole, so it says so
    // instead of following the page's index
    footer: <span data-testid="phase-scope">{phaseScope(ui.index)}</span>});
  // T-2771 / T-3098: Tomorrow's watchlist (RESEARCH) and how the last list did
  if (!view.ideasPrivate) cards.push(...watchlistCards(view, set.focus));
  // T-3397 (owner 12 Nov 2026): the owner's own Kite alerts, a compact list (read only; the trades service's read)
  // T-3799 (owner 17 Nov 2026: the last row left it alone beside empty space): it may take two columns, so it fills the
  // room under the two-column watchlist cards instead of standing in one column of it
  if (view.ownerKite) cards.push({id: 'kite-alerts', title: 'Your Kite alerts', urgency: 'info', w: 2, body: <KiteAlerts now={now} />});
  return finish(cards);

  function finish(list) {
    const shown = list.map(card => withReadFailure(card, view.readFailures?.[READS[card.id]]));
    return orderedSections('dashboard', pagePhase, shown, card => card.urgency, pageOrder('dashboard', pagePhase));
  }
}

/** T-3799: the index block: the one switcher and, under it, the chosen index's cards (indexBlockCards) in three equal
 *  columns (owner 17 Nov 2026: "too much space to the heatmap, reduce it to half"): the day chart and the biggest moves,
 *  then the sectors and the events, then the heatmap (no wider than the others); one column on a phone (chart, map,
 *  moves, sectors, events). T-4056: the same cards for every index with a company list. T-4162: an index with no company
 *  list says so once, in one card in the map's column. */
export function IndexBlock({value, onChoose, cards, cols = null}) {
  // T-3901 (owner 17 Nov 2026: 3 columns per screen, 4 at most; the System page is the reference): the block draws the
  // page grid's own column count (layout.json grid through breakpoint.js, the CardGrid's count), so its columns line up
  // with the cards under it and no block card is wider than one column (the map at most grid.spanMax)
  const n = Math.max(1, cols || LAYOUT.grid.cols.default);   // before the width is known: the default count
  const byId = new Map(cards.map(c => [c.id, c]));
  // T-4162: the one line of an index with no company list is one column wide, never the map's two
  const columns = homeBlockColumns(cards.map(c => c.id), n, LAYOUT.grid, byId.get('heat')?.state === 'na');
  return <section className={styles.focus} data-testid="home-index-block" aria-label="The chosen index">
    <HomeIndexBar value={value} onChoose={onChoose} />
    {columns.length ? <div className={styles.focusRow} data-cols={n}>
      {columns.map(col => <div key={col.ids.join(' ')} className={styles.focusCol} data-span={col.span}
        data-col={col.ids.includes('heat') ? 'map' : undefined}>
        {col.ids.map(id => <PanelCard key={id} c={byId.get(id)} />)}</div>)}
    </div> : null}
  </section>;
}

/** T-3901: the index block's columns at `cols` grid columns, pure: [{ids, span}] in reading order, the spans adding to
 *  at most `cols`. The day chart with the biggest moves under it, the sectors with the events, then the map (one column;
 *  where the grid has a fourth column the map takes the rest, never more than layout.json grid.spanMax). One column (a
 *  phone): every card in the phone's order. T-4056: every index draws these columns (no layout of its own). T-4162:
 *  slimMap = the map's card holds one line (an index with no company list): one column, like every other card. */
export function homeBlockColumns(ids, cols, rules = LAYOUT.grid, slimMap = false) {
  const has = new Set(ids);
  const pick = list => list.filter(id => has.has(id));
  if (cols <= 1) return ids.length ? [{ids: pick(['index-today', 'heat', 'moves', 'sectors', 'events']), span: 1}] : [];
  const groups = [pick(['index-today', 'moves']), pick(['sectors', 'events'])].filter(g => g.length);
  const out = groups.map(g => ({ids: g, span: 1}));
  if (has.has('heat')) {
    if (out.length >= cols) out[cols - 1] = {ids: [...out[cols - 1].ids, 'heat'], span: 1};
    else out.push({ids: ['heat'], span: slimMap ? 1 : Math.max(1, Math.min(spanLimit(cols, rules), cols - out.length))});
  }
  return out.slice(0, cols);
}

/** The display name of an index in any form ('BSE:SNSX50' -> 'SENSEX 50'; 'NSE:NIFTY 500' -> 'NIFTY 500'). */
export const indexDisplayName = name => (name ? indexEntry(name)?.label || String(name).replace(/^(NSE|BSE):/, '') : '');

/** The recap card's scope line: the plan covers NIFTY 50 and all indices together, never one chosen index alone.
 *  T-3799 (owner 17 Nov 2026: a dangling "NIFTY 50 and the market as a whole"): a complete sentence. */
export const phaseScope = index => (index === 'NIFTY' ? 'This covers NIFTY 50 and the market as a whole.'
  : 'This covers NIFTY 50 and the market as a whole: the market plan has no recap of this index alone.');

/** Owner 16 Nov 2026: the page's one index switcher (home-index.js), in the page's top band; it scrolls sideways in its
 *  own row on a phone. The links open Charts and Option chain on the same index. */
export function HomeIndexBar({value, onChoose}) {
  return <div className={styles.indexBar} data-testid="home-index-bar">
    <ChoiceChips label="Index for this page" testId="home-index-choice" value={value} onChoose={onChoose} choices={homeIndexChoices()}
      extra={indexLinks(value).map(l => <a key={l.href} className="ui-btn" href={l.href} data-testid="home-index-link">{l.label} ›</a>)} />
  </div>;
}

/** Spec row H9: the chosen index expanded (its facts), the rest one compact row each. */
export function EveryIndexBody({rows, chosen, sparks = {}}) {
  const head = rows.find(r => r.symbol === chosen) || null;
  const rest = rows.filter(r => r !== head);
  // T-3799 (owner 17 Nov 2026: "only a few indices on Home show their line chart... add for all"): every index's day
  // line (the same five-minute closes as the chart card); an index whose line is not recorded draws a dashed empty line
  const line = r => <IndexSpark symbol={r.label} closes={sparks[r.symbol]} previous={r.previousClose} className={styles.rowSpark} />;
  return <div data-testid="home-every-index">
    {head ? <div data-testid={`home-index-${head.symbol}`} data-chosen="true">
      {line(head)}
      <FactRows label={head.label} rows={head.recorded ? [{key: 'move', label: head.label, value: head.value, tone: head.tone},
        {key: 'against', label: 'Against yesterday', value: head.against}, {key: 'range', label: 'Today', value: head.range},
        {key: 'lane', label: 'Options lane', value: head.lane.replace(/^Options lane: /, '')}]
        : [{key: 'move', label: head.label, value: head.value}, {key: 'lane', label: 'Options lane', value: head.lane.replace(/^Options lane: /, '')}]} />
    </div> : null}
    <GlanceRows scope="every-index" label="Every index" rows={rest.map(r => ({key: r.symbol, label: <>{line(r)}{r.label}</>, title: r.label,
      value: r.recorded ? `${r.value} · ${r.against.replace(/ \(.*\)$/, '')}` : r.value, tone: r.tone, sentence: r.sentence, testId: `home-index-${r.symbol}`}))} />
  </div>;
}

export function DashboardView({view, ui, set, universe, now, sparks = {}, drawPending = true}) {
  // the news KPI opens its stories on the News page (the stories' one home)
  // T-4020: the trend tile's drawer lists the reading's time, the facts it rests on and the pull-back line
  const kpis = dashboardKpis(view).map(k => (k.id === 'news' ? {...k, detail: <p><a href="/news">Stories on your trades and ideas ›</a></p>}
    : k.id === 'trend' && k.detailLines?.length ? {...k, detail: <ul data-trend-basis="">{k.detailLines.map(l => <li key={l}>{l}</li>)}</ul>} : k));
  const phaseId = view.phase?.id;
  const pagePhase = phaseId === 'PREOPEN' || phaseId === 'EARLY' ? 'preopen' : ['CLOSED', 'HOLIDAY', 'WEEKEND'].includes(phaseId) ? 'closed' : 'session';
  // CLS 0: the grid area is reserved and filled once, when the reads that decide which cards exist have answered
  // T-2555: the cards that always exist show from the start (titles, loading boxes of their final size); the live page
  // inserts them one frame after it mounts, never in the frame that replaces the placeholder
  // T-3799: the chosen index's cards sit with the switcher, first on the page; the market-wide cards follow in the grid,
  // without a card the block already draws (Events moves up beside the sectors when the block has room)
  const block = view.cardsPending && !drawPending ? [] : indexBlockCards({view, ui, set, universe, sparks, now: now ?? Date.now()});
  const inBlock = new Set(block.map(c => c.id));
  const cards = view.cardsPending && !drawPending ? [] : dashboardCards({view, ui, set, sparks, pagePhase, now: now ?? Date.now(), pending: Boolean(view.cardsPending)})
    .filter(c => !inBlock.has(c.id));
  const cols = gridColsFor(useGridCols(false), 'Home', Infinity, LAYOUT.grid);
  return (
    <main className={`${styles.scope} ${styles.screen}`} data-page="dashboard" data-phase={view.phase.id}>
      <h1 className="ui-sr">Home</h1>
      {/* phone only (inventory DASH-30): jump to a section of the stacked cards */}
      <nav className={styles.phoneTabs} aria-label="Home sections">
        {[['index-today', 'Index'], ['heat', 'Heatmap'], ['events', 'Events']].filter(([id]) => id !== 'heat' || inBlock.has('heat')).map(([id, label]) => (
          <button key={id} type="button" onClick={() => document.querySelector(`[data-card="${id}"]`)?.scrollIntoView({block: 'start'})}>{label}</button>))}
      </nav>
      <PageLayout label="Home" kpis={kpis} cards={cards} top={<IndexBlock value={ui.index} onChoose={set.index} cards={block} cols={cols} />} drawers={ui.research ? <ResearchDrawer symbol={ui.research}
        item={universe.items.find(i => i.symbol === ui.research)} indexName={universe.name} now={now} onClose={() => set.research('')} /> : null} />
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
        <h1 className="ui-sr">Home</h1>
        <PageLayout label="Home" kpis={PLACEHOLDER_KPIS} cards={[]} />
      </main>
    );
  }
  return <DashboardLive config={config} />;
}

function DashboardLive({config}) {
  const now = useNow() ?? Date.now();
  // owner 16 Nov 2026: the page's one index choice (?index=, else this viewer's, else NIFTY); the heatmap follows it
  const [index, setIndex] = useState(HOME_INDEX_DEFAULT);
  const [heatOverride, setHeatOverride] = useState(null);   // a focused stock outside the index: NIFTY 500 for this visit
  const selected = heatOverride || heatProvider(index);
  const [heatMode, setHeatMode] = useState('sector');
  const [moversBasis, setMoversBasis] = useState('prev');
  const [research, setResearch] = useState('');
  const [focus, setFocus] = useHeatFocus();   // owner 12 Nov 2026: ?heatmap=SYMBOL
  const [drawPending, setDrawPending] = useState(false);   // T-2555: see DashboardView
  useEffect(() => { const id = requestAnimationFrame(() => setDrawPending(true)); return () => cancelAnimationFrame(id); }, []);

  useEffect(() => {
    setIndex(resolveHomeIndex(window.location.search, readHomeIndex(storage())));
  }, []);

  const phase = phaseAt(config, now);
  const phaseId = phase.id;
  const intervals = dashboardPollIntervals(phaseId);
  const insight = useInsightIndices();
  const catalogue = useIndexCatalogue();
  const universe = useIndexUniverse(selected, intervals.companies);
  const [lastCloseCache, setLastCloseCache] = useState(readLastCloseCache);
  const access = useOwnerTradesAccess();
  const ideasPrivate = access === 'private';   // T-3383: ideas are for the owner and (16 Nov 2026) a tester, never a viewer
  const monitor = useMonitor();
  const plan = usePremarketPlan(true);
  const watchlistLive = useWatchlistLive(plan.data?.tomorrow_watchlist, intervals.companies, {includeUpcoming: true});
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

  const ui = {selected, index, heatMode, moversBasis, research, focus};
  const set = {
    index: v => {
      const next = knownIndex(v) || HOME_INDEX_DEFAULT;
      setIndex(next); setHeatOverride(null); writeHomeIndex(storage(), next);
      try { window.history.replaceState(window.history.state, '', `${window.location.pathname}${searchWithIndex(window.location.search, next)}`); } catch { /* the URL keeps its old choice */ }
    },
    heatMode: setHeatMode, moversBasis: setMoversBasis,
    research: v => setResearch(v || ''),   // T-2120: a tap opens the company details on a phone too
    focus: v => { setFocus(v); setHeatMode('sector'); },
  };
  // a focused stock outside the picked index: the map shows NIFTY 500 (its sector map) for this visit, the choice kept
  const sectorMap = useSectorMap();
  useEffect(() => {
    if (!focus || !universe.items.length || universe.items.some(i => i.symbol === focus) || !sectorMap.has(focus)) return;
    if (selected !== FOCUS_INDEX) setHeatOverride(FOCUS_INDEX);
  }, [focus, universe.items, sectorMap, selected]);
  // T-3799 (live 17 Nov 2026 09:00: before the open every tile read 0.00% while Kite's quotes of today carry no move yet):
  // a quote of today counts as live only once it carries a move; until then the last close is shown, labelled
  const liveToday = universe.items.some(item => item.quoteStatus === 'VALID' && istNow(item.quoteTimestamp)?.date === phase.date
    && Number.isFinite(Number(item.dayChangePct)) && Number(item.dayChangePct) !== 0);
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
  const ownerKite = access === 'owner';   // T-3397: Your Kite alerts is the owner's card alone
  const openTrades = useOpenTradeRows('both', ownerKite);
  const opportunities = useOpportunities(!ideasPrivate);   // T-3765: Home's one opportunities line (the board is on Ideas)
  const dayType = useDayType(!ideasPrivate);   // T-3761: the day-type call and its record, in the Trade ideas card
  const view = {...buildView({config, now, insight, universe: displayUniverse, catalogue, monitor, plan, news, ui, ideasPrivate}), watchlistLive, ownerKite,
    noGttRows: openTrades.data?.ok ? noGttPositionRows(openTrades.data.rows) : [], opportunities: opportunities.data, dayType: dayType.data,
    sectorOf: sym => sectorMap.get(sym) || universe.items.find(i => i.symbol === sym)?.sector || ''};
  if (showLastClose) view.heatFresh = {...view.heatFresh, stale: false, closed: true,
    text: `last close · ${dayLabel(closeSnapshot.date)}`, title: `Company values from the last session close · ${dayLabel(closeSnapshot.date)}`};
  // T-1412: the day lines load after the page (their own read), drawn into a reserved box, so nothing shifts
  // T-3799: every index the app tracks (lib/indices.js, the one list), not two: the chart card and each Every index row
  const sparks = useIndexSparks(INDEX_ROOTS, LIVE_PHASES.includes(view.phase?.id), view.phase?.date || null);
  return <DashboardView view={view} ui={ui} set={set} universe={displayUniverse} now={now} sparks={sparks} drawPending={drawPending} />;
}

