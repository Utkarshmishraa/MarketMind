'use client';
// Owner 8 Nov 2026 (Trades rebuild): the Trades page. ONE read, the trades service's prepared view (hooks/useTradesView,
// GET /api/trades/personal/view), then only its changes. The strip: net today, open P&L, net this week (lib/trade-totals,
// shared with Holdings). Owner 10 Nov 2026 (the old page's organisation, review
// local-data/reviews/2026-11-10-trades-history-layout.md): Open (was Today) = the left menu (open positions, closed trades, the
// alerts on your trades, the check against Kite folded) and the selected trade's cards; History = the closed trades and
// ONE view at a time (Performance, or Journal and evening notes). Anyone but the owner sees one private line.
// Decision support only: nothing here places, modifies or cancels an order.
import {useEffect, useState} from 'react';
import {useRouter, useSearchParams} from 'next/navigation';
import {PageLayout} from '@/components/ui';
import Loading from '@/components/ui/Loading';
import {useNow} from '@/components/ui/use-now';
import {useOwnerTradesAccess} from '@/lib/use-shell-status';
import {useShellSession} from '@/lib/shell-session';
import {PRIVATE_LINE} from '@/lib/owner-private.mjs';
import {totalsKpis} from '@/lib/trade-totals';
import {rowsOf, viewScope} from '@/lib/trades-view';
import {useAccountChoice} from '@/lib/account-choice';
import AccountSelector from '@/components/ui/AccountSelector';
import {useTradesView} from '@/hooks/useTradesView';
import TradesList from './TradesList';
import {ClosedFile, OpenFile} from './TradeFile';
import {TargetsCard} from './OpenFacts';
import Results from './Results';
import {GttDays} from './GttPlan';
import Performance from './Performance';
import {historyCards, journalCards, useTradesHistory} from './history/history-cards';
import {useDataset, useServedSchedule} from '@/hooks/query-core';
import {extraKpis, oneCountTotals, shortKpiLabels} from './trades-extras';
import TradebookImport from './TradebookImport';
import PullbackRead from './PullbackRead';
import PortfolioRisk from './PortfolioRisk';
import EveningNotes from './EveningNotes';
import {TradeAlerts} from './history/DayAndAlerts';
import {EVENING_NOTES_ANCHOR, atEveningNotes} from './evening-notes';
import styles from './Trades.module.css';
import StrategiesView from './strategies/StrategiesView';   // T-3527: Trades > Strategies
import PositionRecovery from './strategies/RecoveryCard';   // owner 15 Nov 2026: chance to recover by expiry

/** The rows the page can select, open first (the first open row is selected until you pick one). */
export function selectable(view) {
  const open = rowsOf(view?.parts?.open).map(r => ({kind: 'open', row: r}));
  const closed = rowsOf(view?.parts?.closed).map(r => ({kind: 'closed', row: r}));
  return [...open, ...closed];
}

/** The cards beside the list once the view has landed (pure; tests render it with a fixed view). Before that the page
 *  draws no card: the list's one loading line holds the screen, so nothing in view moves when the view lands (T-2604).
 *  Today = the selected trade's own facts (its file, the AI pullback read of a held position). History = one view:
 *  Performance (the last 30 days, the period figures, gave back, what to fix, rule adherence, trade R buckets, calendar,
 *  your day vs the ideas; the tables folded as before) or Journal and evening notes (notes, manual journal, import). */
export function tradesCards({view, selected, now, canTrack = false, history = null, schedule = null, tab = 'today', historyView = 'performance'}) {
  const parts = view?.parts || {};
  if (tab === 'history') {
    if (historyView === 'journal') return journalCards({schedule, notes: <EveningNotes />, importer: <TradebookImport />});
    const results = parts.results?.state === 'ok' ? parts.results.performance || null : null;
    const perf = history ? historyCards({history, fallback: results, schedule})
      : results ? [{id: 'performance', title: 'Performance · last 30 days', w: 2, body: <Performance perf={results} />}] : [];   // T-3284
    // T-3420: the system's shadow GTT plan vs your own exits, per day of closed trades
    const gtt = {id: 'gtt-vs', title: 'System GTT plan vs you', body: <GttDays part={parts.gtt} />};
    return [{id: 'results', title: 'Last 30 days', body: <Results part={parts.results} />}, gtt, ...perf];
  }
  // UI spec TO6 (16 Nov: one card held the position, the ladder, the tiles and the events, 795 px in 538): an open
  // position is two cards, "Position now" and "Targets and stop" (the ladder)
  const open = selected?.kind === 'open';
  const file = selected
    ? {id: 'trade', title: open ? 'Position now' : 'Trade file', w: 2,
      body: open ? <OpenFile row={selected.row} now={now} canTrack={canTrack} ladder={false} /> : <ClosedFile row={selected.row} now={now} />}
    : {id: 'trade', title: 'Trade file', w: 2, body: <p className="ui-state" data-testid="no-trade">No trade yet: pick one in the list when there is.</p>};
  const ladder = open ? [{id: 'targets', title: 'Targets and stop', body: <TargetsCard row={selected.row} now={now} />}] : [];
  // owner 7 Nov 2026: the Pullback read of the selected open position, labelled AI (the service's stored read only)
  const pullback = selected?.kind === 'open' ? [{id: 'pullback', title: 'Pullback read', chip: <span className="ui-chip" data-tone="info">AI</span>,
    body: <PullbackRead positionId={selected.row.id} />}] : [];
  // owner 13 Nov 2026: Alerts on your trades sits right below the Pullback read (was at the foot of the list)
  const alerts = {id: 'alerts', title: 'Alerts on your trades', body: <div data-testid="list-alerts"><TradeAlerts now={now} /></div>};
  // T-3528: the whole book's risk (net Greeks, stress, margin, hedge effect), information only, under the alerts
  const risk = {id: 'portfolio-risk', title: 'Portfolio risk', body: <PortfolioRisk />};
  // owner 15 Nov 2026: the chance to recover by expiry of the selected open position (owner's own read: the workbench)
  const recover = selected?.kind === 'open' && canTrack ? [{id: 'recovery', title: 'Chance to recover by expiry',
    body: <PositionRecovery positionId={selected.row.id} />}] : [];
  return [file, ...ladder, ...recover, ...pullback, alerts, risk];
}

export const HISTORY_VIEWS = Object.freeze([['performance', 'Performance'], ['journal', 'Journal and evening notes']]);

/** History's view buttons: one view at a time, as the old page. */
export function HistoryViews({value, onChange}) {
  return <div className={styles.syncLine} role="group" aria-label="History view" data-testid="history-views">
    {HISTORY_VIEWS.map(([k, label]) => <button key={k} type="button" className={styles.pill} aria-pressed={value === k}
      data-view={k} onClick={() => onChange?.(k)}>{label}</button>)}
  </div>;
}

export function TradesView({view, loading, error, now, selectedId, onSelect, onSync, syncing, syncMsg, canTrack = false, history = null, schedule = null,
  tab = 'today', historyView = 'performance', onHistoryView = null, filter = 'all', onFilter = null, sortByRisk = false, riskDay = null,
  seen = null, session = null}) {
  const all = selectable(view);
  const selected = all.find(s => s.row.id === selectedId) || all[0] || null;
  const parts = view?.parts || {};
  // owner 11 Nov 2026: the old Today strip's Won / lost, Given back, Rules broken and Room today beside the totals
  const kpis = [...shortKpiLabels(totalsKpis(oneCountTotals(parts.totals || null), {loading, builtAt: view?.builtAt || null})),
    ...(tab === 'today' ? extraKpis({totals: parts.totals?.state === 'ok' ? parts.totals : null, notes: parts.notes,
      open: rowsOf(parts.open), closed: rowsOf(parts.closed), riskDay, loading: !view && !error, sessionMode: session, scope: viewScope(view)}) : [])];
  // T-3419: the one Kite account selector (A, B, Both) heads Today and History alike; drawn with two accounts only
  const selector = <AccountSelector choices={view?.choices} />;
  const top = tab === 'history' ? <div className={styles.syncLine}>{selector}<HistoryViews value={historyView} onChange={onHistoryView} /></div> : selector;
  const label = tab === 'history' ? 'Trades · History' : view?.parts?.totals?.today?.is_today === false ? `Trades · ${view.parts.totals.today.label}` : 'Trades · Open';
  return <main className={styles.scope} data-testid="trades-page" data-tab={tab} data-view={tab === 'history' ? historyView : 'trade'}>
    <h1 className="ui-sr">{label}</h1>
    <PageLayout label={label} kpis={kpis} top={(view?.choices || []).length > 1 || tab === 'history' ? top : null}
      list={<TradesList view={view} error={error} now={now} selectedId={selected?.row.id || null} onSelect={onSelect}
        onSync={onSync} syncing={syncing} syncMsg={syncMsg} tab={tab} filter={filter} onFilter={onFilter} sortByRisk={sortByRisk} seen={seen} riskDay={riskDay} />}
      cards={view ? tradesCards({view, selected, now, canTrack, history, schedule, tab, historyView}) : error ? [{id: 'trade', title: 'Your trades', w: 2,
        body: <p className="ui-state" data-tone="act" data-testid="view-unreadable">Your trades could not be read: {error}</p>}] : undefined} />
  </main>;
}

function OwnerTrades() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = params?.get('tab') === 'history' ? 'history' : 'today';
  const now = useNow() ?? Date.now();
  const [account] = useAccountChoice();   // T-3419: the viewer's Kite account choice (default B, the main book)
  const {view, loading, error, sync, syncing} = useTradesView(account);
  const history = useTradesHistory(tab === 'history', account);
  const schedule = useServedSchedule();
  const [selectedId, setSelectedId] = useState(null);
  const [syncMsg, setSyncMsg] = useState('');
  const [historyView, setHistoryView] = useState('performance');
  const [filter, setFilter] = useState('all');   // the old list's red chips (Rule broken / No stop)
  const sortByRisk = params?.get('sort') === 'risk';   // the header's open-risk link and the Desk's stop line
  const riskDay = useDataset('riskDay')?.data ?? null;   // the header's shared read (no read of its own): Room today
  const session = useShellSession();   // T-2856: the shell's one session answer (before-the-open words)
  useEffect(() => { const id = params?.get('trade'); if (id) setSelectedId(id); }, [params]);   // ?trade=<id> opens that trade
  useEffect(() => {   // the Dashboard's evening recap link (EVENING_NOTES_HREF): History's journal view, at the evening notes
    if (tab === 'history' && atEveningNotes(window.location.hash)) setHistoryView('journal');
  }, [tab]);
  useEffect(() => {
    if (view && atEveningNotes(window.location.hash)) document.getElementById(EVENING_NOTES_ANCHOR)?.scrollIntoView?.();
  }, [Boolean(view), tab, historyView]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // the old page's F key: the selected trade's chart link (nothing is read here until it opens)
    const onKey = e => {
      if ((e.key !== 'f' && e.key !== 'F') || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName || '')) return;
      document.querySelector('[data-chart-link="true"]')?.click();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const [seen, markSeen] = useReviewSeen(view?.parts?.totals?.week?.to || null);   // REVIEW READY (this browser only)
  // on History a picked trade opens with its own facts on Today, where the trade file lives
  const select = id => { markSeen(id); return tab === 'history' ? router.push(`/trades?trade=${encodeURIComponent(id)}`) : setSelectedId(id); };
  async function onSync() {
    setSyncMsg('');
    try { await sync(); setSyncMsg('Kite read asked for'); } catch (e) { setSyncMsg(`Sync could not run: ${e?.message || 'no answer'}`); }
  }
  return <TradesView view={view} loading={loading} error={error} now={now} selectedId={selectedId} onSelect={select} tab={tab}
    onSync={onSync} syncing={syncing} syncMsg={syncMsg} canTrack history={tab === 'history' ? history : null} schedule={schedule}
    historyView={historyView} onHistoryView={setHistoryView} filter={filter} onFilter={setFilter} sortByRisk={sortByRisk} riskDay={riskDay} seen={seen} session={session} />;
}

/** Owner 2 Nov 2026 (restored 11 Nov): the trades of the session you opened, kept per session in this browser only (a
 *  per-viewer convenience), so REVIEW READY marks only the closes you have not looked at yet and survives a reload. */
export const REVIEW_SEEN_KEY = 'mia.trades.reviewSeen';
function useReviewSeen(session) {
  const [seen, setSeen] = useState(null);
  useEffect(() => {
    if (!session) return;
    try { const v = JSON.parse(window.localStorage.getItem(REVIEW_SEEN_KEY) || 'null'); setSeen(new Set(v?.session === session ? v.ids : [])); }
    catch { setSeen(new Set()); }
  }, [session]);
  const mark = id => setSeen(s => {
    if (!s || s.has(id)) return s;
    const next = new Set(s).add(id);
    try { window.localStorage.setItem(REVIEW_SEEN_KEY, JSON.stringify({session, ids: [...next]})); } catch { /* convenience only */ }
    return next;
  });
  return [seen, mark];
}

export default function TradesPage() {
  const access = useOwnerTradesAccess();
  const params = useSearchParams();
  // T-3527 (owner 14 Nov 2026): ?tab=strategies is the Strategies view (its own read; the Trades view is not read there)
  if (access === 'owner') return params?.get('tab') === 'strategies' ? <StrategiesView /> : <OwnerTrades />;
  return <main className={styles.scope} data-testid="personal-trades-private">
    {access === 'pending' ? <Loading label="Loading Trades" /> : <p className="ui-state" data-testid="owner-trades-private">{PRIVATE_LINE}</p>}
  </main>;
}
