'use client';
// T-395 Dashboard, "the market at a glance". One question per region: what is the market doing
// (KPI line, indices), what is moving (heatmap band, movers, sectors), what needs me (a desk summary with a link).
// Decides nothing: no Approve/Reject, no buy/sell words, no chart until the user asks for one (Live chart page).
import {useCallback, useEffect, useMemo, useState} from 'react';
import {dashboardPollIntervals, useIndexCatalogue, useIndexUniverse, useInsightIndices} from '../dashboard/useDashboardData';
import {LIVE_PHASES, useIndexSparks} from './IndexSpark';
import styles from './Dashboard.module.css';
import {
  breadthView, closeWording, openRiskView, deskSummary, eventsView, freezeNote, freshness, gapFor, indexName,
  movers, newestStamp, prevDayRange, price, PROVIDER, sectorStats, signedPct, signedPts, indexPercentText, UNAVAILABLE,
  vixView, yourDayView, ageSeconds, ageText, isLoading, LOADING,
} from './model';
import {timestampAge} from '@/lib/ist-format';
import {dayLabel, hmText, istNow, phaseAt} from './schedule';
import {WHY} from './teaching';
import {useAcks, useMonitor, useNow, usePremarketPlan, useRiskDay} from './useDashboard';
import {
  DeskCard, GlossaryPanel, HeatBand, MarketLine, MoversCard, PreOpenCard, SectorsCard, TopBar,
} from './parts';
import ResearchDrawer from './ResearchDrawer';
import MorningBrief from './MorningBrief';
import EveningRecap from './EveningRecap';

const FAVOURITES = ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100'];
const INDEX_KEY = 'mia.dash.index';
const LAST_CLOSE_KEY = 'mia.dash.last-close.v1';
const PRE_PHASES = new Set(['EARLY', 'PREOPEN', 'OPENING']);
const CLOSE_CACHE_PHASES = new Set(['POSTAUCTION', 'CLOSED']);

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
export function buildView({config, now, insight, universe, catalogue, monitor, acks, riskDay, plan, ui}) {
  const phase = phaseAt(config, now);
  const staleSeconds = config?.staleSeconds ?? null;
  const indexRows = (insight?.data?.indices || []).map(r => {
    const previous = r.last_session;
    const usePrevious = ['EARLY', 'PREOPEN'].includes(phase.id) && previous
      && Number.isFinite(Number(previous.close)) && Number.isFinite(Number(previous.change))
      && Number.isFinite(Number(previous.change_pct)) && Number.isFinite(Number(previous.previous_close));
    return {...r, ...(usePrevious ? {last: previous.close, change: previous.change,
      percent_change: previous.change_pct, previous_close: previous.previous_close,
      move_label: `last session · ${previous.date}`} : {}),
    provider: PROVIDER[r.symbol] || null};
  });
  const indexStamp = newestStamp(indexRows.map(r => r.timestamp)) || insight?.data?.orchestrator?.observed_at || null;
  const indexFresh = {...freshness(indexStamp, now, staleSeconds, phase), error: insight?.error || ''};
  if (insight?.error) { indexFresh.stale = true; indexFresh.text = `refresh failed (${insight.error}) · ${indexFresh.text}`; }
  const t = phase.times || {};
  const indexFrozen = phase.indexFrozen ? `index frozen ${hmText(t.indexFrozen?.[0])}–${hmText(t.indexFrozen?.[1])} · official close after ${hmText(t.indexCloseKnown)}` : '';
  const frozen = freezeNote(phase);

  const items = universe?.items || [];
  const heatStamp = newestStamp(items.map(i => i.quoteTimestamp));
  const heatFresh = freshness(heatStamp, now, staleSeconds, phase);
  const sectors = sectorStats(items);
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

  const nifty = indexRows.find(r => r.symbol === 'NIFTY');
  const vix = vixView(insight?.data?.vix, phase);
  const breadth = breadthView(insight);
  const best = sectors[0], worst = sectors.length > 1 ? sectors[sectors.length - 1] : null;
  // T-547: until the desk monitor (or /risk-day) first answers, these read "loading…", never UNAVAILABLE
  const monitorLoading = isLoading(monitor);
  const desk = monitorLoading ? {available: false, loading: true, reason: 'waiting for the desk monitor'}
    : deskSummary(monitor?.data, acks?.data, now, {monitorError: monitor?.error, acksError: acks?.error});
  const yourDay = monitorLoading ? {main: LOADING, sub: 'waiting for the Trade Tracker day summary', loading: true}
    : yourDayView(monitor?.data, monitor?.error);
  const openRisk = monitorLoading || isLoading(riskDay)
    ? {...openRiskView(null, {riskDay: {}}), value: null, main: LOADING, loading: true, reason: 'waiting for /api/orchestrator/risk-day'}
    : openRiskView(monitor?.data, {monitorError: monitor?.error, riskDay: riskDay?.data, riskDayError: riskDay?.error});
  const closeLabel = indexFresh.preopen ? '' : closeWording(phase);

  const kpis = [
    {id: 'nifty', label: 'NIFTY 50', main: nifty ? price(nifty.last) : UNAVAILABLE, tone: nifty ? (Number(nifty.change) > 0 ? 'up' : Number(nifty.change) < 0 ? 'down' : 'flat') : undefined,
      sub: nifty ? `${nifty.move_label ? `${nifty.move_label} · ` : ''}${signedPts(nifty.change)} · ${indexPercentText(nifty)} · ${indexFrozen || indexFresh.text}` : (insight?.error || 'index feed loading'),
      stale: indexFresh.stale || Boolean(indexFrozen), why: WHY.nifty},
    {id: 'needs', label: 'Needs you', href: '/orchestrator', main: desk.available ? `${desk.critical} critical · ${desk.toDecide} to decide` : desk.loading ? LOADING : UNAVAILABLE,
      tone: desk.available && desk.critical ? 'critical' : undefined, sub: desk.available ? 'on the desk' : desk.reason, why: WHY.needs},
    {id: 'vix', label: 'India VIX', main: vix.main, sub: vix.sub, tone: vix.preopen ? undefined : (Number(vix.change) > 0 ? 'up' : Number(vix.change) < 0 ? 'down' : 'flat'),
      stale: indexFresh.stale, why: WHY.vix},
    {id: 'day', label: 'Your day', main: yourDay.main, sub: yourDay.sub, tone: yourDay.tone, why: WHY.day},
    {id: 'breadth', label: 'Breadth', main: breadth.main, sub: `${breadth.sub}${frozen ? ' · frozen (auction)' : indexFresh.preopen ? ` · ${indexFresh.text}` : ''}`, stale: Boolean(frozen) || indexFresh.stale, why: WHY.breadth},
    {id: 'sectors', label: 'Best / worst sector', main: best ? `${best.name}${worst ? ` / ${worst.name}` : ''}` : '—',
      sub: best ? `${signedPct(best.avg)}${worst ? ` / ${signedPct(worst.avg)}` : ''}${frozen ? ' · frozen (auction)' : ''}` : 'needs company quotes', stale: Boolean(frozen) || heatFresh.stale, why: WHY.sectors},
  ];

  const gaps = ['NIFTY', 'BANKNIFTY'].map(s => ({symbol: s, name: indexName({symbol: s}), ...gapFor(indexRows.find(r => r.symbol === s), phase)}));
  const prevRanges = ['NIFTY', 'BANKNIFTY'].map(s => ({symbol: s, name: indexName({symbol: s}), text: prevDayRange(plan?.data, s)}));
  const events = eventsView(plan?.data, plan?.error);
  const moverLists = movers(items, ui.moversBasis, 6, phase);
  const briefMovers = {unavailable: moverLists.unavailable,
    rising: moverLists.rising.map(row => ({...row, displayMove: signedPct(row.move)})),
    falling: moverLists.falling.map(row => ({...row, displayMove: signedPct(row.move)}))};

  return {
    phase, kiteAge: {...indexFresh, text: indexFrozen || closeLabel ? `${indexFrozen || closeLabel} · ${indexFresh.text}` : indexFresh.text}, indexRows, indexFresh,
    indexLoading: !insight?.data && !insight?.error, indexFrozen,
    vix, kpis, groups, choices, more, selectable, heatFresh, frozen, sectors, breadth, desk, yourDay, openRisk,
    gaps, prevRanges, events, showPre: PRE_PHASES.has(phase.id), plan: plan?.data, planError: plan?.error || '',
    dashboardSource: `Dashboard company quotes · ${universe?.source || 'Kite quote snapshot'}`,
    dashboardAsOf: newestStamp(items.map(item => item.quoteTimestamp)),
    dashboardStale: heatFresh.stale || Boolean(frozen),
    dashboardLoading: universe?.status === 'LOADING' || universe?.status === 'SWITCHING',
    moverLists, briefMovers,
    sectorLeaders: best ? [{...best, displayMove: signedPct(best.avg)}] : [],
    sectorLaggards: worst ? [{...worst, displayMove: signedPct(worst.avg)}] : [],
    rowAge: row => { const s = ageSeconds(row.timestamp, now); return <span title={timestampAge(row.timestamp, now).title}>{s === null ? 'price age unknown' : `price ${ageText(s)} old`}</span>; },
  };
}

export function DashboardView({view, ui, set, universe, now, sparks = {}}) {
  const {phase} = view;
  // T-552: one screen. The root is a full-height column (strip, market line, board, footer); the board is a CSS grid
  // that takes the rest of the height, every panel stretches to its cell and scrolls inside only when it overflows.
  return (
    <main className={`${styles.root} ${styles.screen}`} data-phase={phase.id} data-tab={ui.phoneTab} data-layout="one-screen">
      <TopBar kiteAge={view.kiteAge} onGlossary={() => set.glossary(!ui.glossary)} />
      {ui.glossary && <GlossaryPanel onClose={() => set.glossary(false)} />}
      {view.showPre && view.plan?.morning_brief && <MorningBrief plan={view.plan} leaders={view.sectorLeaders} laggards={view.sectorLaggards} movers={view.briefMovers}
        source={view.dashboardSource} asOf={view.dashboardAsOf} stale={view.dashboardStale} loading={view.dashboardLoading} error={view.planError} />}
      <EveningRecap plan={view.plan} />
      <div>
        <MarketLine rows={view.indexRows} loading={view.indexLoading} kpis={view.kpis} breadth={view.breadth} phase={phase} fresh={view.indexFresh} frozen={view.indexFrozen}
          selected={ui.selected} selectable={view.selectable} onSelect={set.selected} rowAge={view.rowAge} why={ui.why} onWhy={set.why} sparks={sparks} />
      </div>
      {view.showPre && !view.plan?.morning_brief && <PreOpenCard phaseId={phase.id} gaps={view.gaps} vix={view.vix} events={view.events} prevRanges={view.prevRanges} />}
      <nav className={styles.phoneTabs} aria-label="Dashboard sections">
        {[['idx', 'Indices'], ['mov', 'Movers'], ['desk', 'Desk']].map(([id, label]) => (
          <button key={id} type="button" aria-pressed={ui.phoneTab === id} onClick={() => set.phoneTab(id)}>{label}</button>))}
      </nav>
      <div className={styles.board} data-testid="dash-board">
        <HeatBand universe={universe} groups={view.groups} mode={ui.heatMode} onMode={set.heatMode} choices={view.choices} more={view.more}
          selected={ui.selected} onSelect={set.selected} onOpen={set.research} frozen={view.frozen} fresh={view.heatFresh} />
        <div className={styles.marketPanels}>
        <SectorsCard sectors={view.sectors} frozen={view.frozen} fresh={view.heatFresh} universeName={universe.name} why={ui.why} onWhy={set.why} whyText={WHY.sectors} />
        <div className={styles.cell}>
          <MoversCard lists={view.moverLists} basis={ui.moversBasis} onBasis={set.moversBasis}
            onOpen={set.research} frozen={view.frozen} fresh={view.heatFresh} universeName={universe.name} />
        </div>
        </div>
        <div className={styles.cell}>
          <DeskCard desk={view.desk} yourDay={view.yourDay} openRisk={view.openRisk} why={ui.why} onWhy={set.why} />
        </div>
      </div>
      {ui.research && <ResearchDrawer symbol={ui.research} item={universe.items.find(i => i.symbol === ui.research)} indexName={universe.name}
        now={now} onClose={() => set.research('')} />}
      <footer className={styles.footer}>Decision support only. MarketMind never places, modifies or cancels an order.<span className={styles.phoneFooter}>On a phone the heatmap, sectors and research are hidden; open on the PC.</span></footer>
    </main>
  );
}

/**
 * Every region of the dashboard is derived from the browser clock (session phase, "price 3s old", freshness chips),
 * and the server renders at another instant, often in another time zone. The retired DashSwitch hid this by rendering
 * nothing until mount; since the page mounts the dashboard directly, the server and the first client render show the
 * same stable placeholder and the clock-derived board renders only after mount (same rule as HeaderStatus's clock).
 */
export default function Dashboard({config}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => { setMounted(true); }, []);
  if (!mounted) {
    return (
      <main className={`${styles.root} ${styles.screen}`} data-layout="one-screen" data-testid="dash-placeholder" aria-busy="true">
        <p className={styles.empty} role="status">Loading the market at a glance…</p>
      </main>
    );
  }
  return <DashboardLive config={config} />;
}

function DashboardLive({config}) {
  const now = useNow(1000);
  const [selected, setSelected] = useState('NSE:NIFTY 50');
  const [heatMode, setHeatMode] = useState('sector');
  const [moversBasis, setMoversBasis] = useState('prev');
  const [moversSide, setMoversSide] = useState('up');
  const [why, setWhy] = useState('');
  const [glossary, setGlossary] = useState(false);
  const [phoneTab, setPhoneTab] = useState('idx');
  const [research, setResearch] = useState('');
  const [phone, setPhone] = useState(false);

  useEffect(() => {
    setSelected(readPref(INDEX_KEY, 'NSE:NIFTY 50'));
    const mq = window.matchMedia?.('(max-width: 779px)');
    const sync = () => setPhone(Boolean(mq?.matches));
    sync(); mq?.addEventListener?.('change', sync);
    return () => mq?.removeEventListener?.('change', sync);
  }, []);

  const phase = phaseAt(config, now);
  const phaseId = phase.id;
  const intervals = dashboardPollIntervals(phaseId);
  const insight = useInsightIndices(intervals.indices);
  const catalogue = useIndexCatalogue();
  const universe = useIndexUniverse(selected, intervals.companies);
  const [lastCloseCache, setLastCloseCache] = useState(readLastCloseCache);
  const monitor = useMonitor();
  const riskDay = useRiskDay();
  const plan = usePremarketPlan(true);
  const criticalKeys = useMemo(() => (monitor.data?.alerts || []).filter(a => String(a.tier || '').toLowerCase() === 'critical').map(a => a.event_id), [monitor.data]);
  const acks = useAcks(criticalKeys);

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

  const ui = {selected, heatMode, moversBasis, moversSide, why, glossary, phoneTab, research};
  const openResearch = useCallback(symbol => { if (!phone) setResearch(symbol); }, [phone]);
  const set = {
    selected: v => { setSelected(v); writePref(INDEX_KEY, v); }, heatMode: setHeatMode, moversBasis: setMoversBasis, moversSide: setMoversSide,
    why: setWhy, glossary: setGlossary, phoneTab: setPhoneTab,
    research: v => (v ? openResearch(v) : setResearch('')),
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
  const view = buildView({config, now, insight, universe: displayUniverse, catalogue, monitor, acks, riskDay, plan, ui});
  if (showLastClose) view.heatFresh = {...view.heatFresh, stale: false, closed: true,
    text: `last close · ${dayLabel(closeSnapshot.date)}`, title: `Company values from the last session close · ${dayLabel(closeSnapshot.date)}`};
  const sparks = useIndexSparks((view.indexRows || []).map(r => r.symbol), LIVE_PHASES.includes(view.phase?.id));
  return <DashboardView view={view} ui={ui} set={set} universe={displayUniverse} now={now} sparks={sparks} />;
}

