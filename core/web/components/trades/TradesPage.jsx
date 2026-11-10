'use client';
// Owner 8 Nov 2026 (Trades rebuild): the Trades page. ONE read, the trades service's prepared view (hooks/useTradesView,
// GET /api/trades/personal/view), then only its changes. The strip: net today, open P&L, net this week (lib/trade-totals,
// shared with Holdings). The left menu: open positions first, then closed trades. The cards: the selected trade's file
// and the check against Kite. Your trades come from Kite automatically. Anyone but the owner sees one private line.
// Decision support only: nothing here places, modifies or cancels an order.
import {useEffect, useState} from 'react';
import {useRouter, useSearchParams} from 'next/navigation';
import {PageLayout} from '@/components/ui';
import Loading from '@/components/ui/Loading';
import {useNow} from '@/components/ui/use-now';
import {useOwnerTradesAccess} from '@/lib/use-shell-status';
import {PRIVATE_LINE} from '@/lib/owner-private.mjs';
import {totalsKpis} from '@/lib/trade-totals';
import {rowsOf} from '@/lib/trades-view';
import {useTradesView} from '@/hooks/useTradesView';
import TradesList from './TradesList';
import {ClosedFile, OpenFile} from './TradeFile';
import KiteCheck from './KiteCheck';
import Results from './Results';
import Performance from './Performance';
import {historyCards, useTradesHistory} from './history/history-cards';
import {useServedSchedule} from '@/hooks/query-core';
import TradebookImport from './TradebookImport';
import PullbackRead from './PullbackRead';
import EveningNotes from './EveningNotes';
import {EVENING_NOTES_ANCHOR} from './evening-notes';
import styles from './Trades.module.css';

/** The rows the page can select, open first (the first open row is selected until you pick one). */
export function selectable(view) {
  const open = rowsOf(view?.parts?.open).map(r => ({kind: 'open', row: r}));
  const closed = rowsOf(view?.parts?.closed).map(r => ({kind: 'closed', row: r}));
  return [...open, ...closed];
}

/** The cards beside the list once the view has landed (pure; tests render it with a fixed view). Before that the page
 *  draws no card: the list's one loading line holds the screen, so nothing in view moves when the view lands (T-2604).
 *  Owner 10 Nov 2026 ("refactor, never redesign"; the old page's places): Today = the selected trade's own facts (its
 *  file, the AI pullback read of a held position) and the check against Kite; History (?tab=history) = Performance (the
 *  last 30 days, the period figures, calendar, R buckets, rule adherence, what to fix, gave back, your day vs the ideas,
 *  the alerts on your trades), then the journal (manual trade journal, evening notes, tradebook import). */
export function tradesCards({view, selected, now, onSetPlan, history = null, schedule = null, tab = 'today'}) {
  const parts = view?.parts || {};
  if (tab === 'history') {
    const results = parts.results?.state === 'ok' ? parts.results.performance || null : null;
    const perf = history ? historyCards({history, fallback: results, now, schedule})
      : results ? [{id: 'performance', title: 'Performance · last 30 days', w: 2, body: <Performance perf={results} />}] : [];   // T-3284
    return [{id: 'results', title: 'Last 30 days', body: <Results part={parts.results} />}, ...perf.filter(c => c.id !== 'journal'),
      ...perf.filter(c => c.id === 'journal'), {id: 'notes', title: 'Evening notes', body: <EveningNotes />},
      {id: 'import', title: 'Import tradebook', body: <TradebookImport />}];
  }
  const file = selected
    ? {id: 'trade', title: selected.kind === 'open' ? 'Open position' : 'Trade file', w: 2,
      body: selected.kind === 'open' ? <OpenFile row={selected.row} now={now} onSetPlan={onSetPlan} /> : <ClosedFile row={selected.row} now={now} />}
    : {id: 'trade', title: 'Trade file', w: 2, body: <p className="ui-state" data-testid="no-trade">No trade yet: pick one in the list when there is.</p>};
  // owner 7 Nov 2026: the Pullback read of the selected open position, labelled AI (the service's stored read only)
  const pullback = selected?.kind === 'open' ? [{id: 'pullback', title: 'Pullback read', chip: <span className="ui-chip" data-tone="info">AI</span>,
    body: <PullbackRead positionId={selected.row.id} />}] : [];
  return [file, ...pullback, {id: 'kite', title: 'Check against Kite', body: <KiteCheck part={parts.kite} />}];
}

export function TradesView({view, loading, error, now, selectedId, onSelect, onSync, syncing, syncMsg, onSetPlan, history = null, schedule = null, tab = 'today'}) {
  const all = selectable(view);
  const selected = all.find(s => s.row.id === selectedId) || all[0] || null;
  const kpis = totalsKpis(view?.parts?.totals || null, {loading, builtAt: view?.builtAt || null});
  const label = tab === 'history' ? 'Trades · History' : view?.parts?.totals?.today?.is_today === false ? `Trades · ${view.parts.totals.today.label}` : 'Trades · Today';
  return <main className={styles.scope} data-testid="trades-page" data-tab={tab}>
    <h1 className="ui-sr">{label}</h1>
    <PageLayout label={label} kpis={kpis}
      list={<TradesList view={view} error={error} now={now} selectedId={selected?.row.id || null} onSelect={onSelect}
        onSync={onSync} syncing={syncing} syncMsg={syncMsg} />}
      cards={view ? tradesCards({view, selected, now, onSetPlan, history, schedule, tab}) : error ? [{id: 'trade', title: 'Your trades', w: 2,
        body: <p className="ui-state" data-tone="act" data-testid="view-unreadable">Your trades could not be read: {error}</p>}] : undefined} />
  </main>;
}

function OwnerTrades() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = params?.get('tab') === 'history' ? 'history' : 'today';
  const now = useNow() ?? Date.now();
  const {view, loading, error, sync, syncing, setPlan} = useTradesView();
  const history = useTradesHistory(tab === 'history');
  const schedule = useServedSchedule();
  const [selectedId, setSelectedId] = useState(null);
  const [syncMsg, setSyncMsg] = useState('');
  useEffect(() => { const id = params?.get('trade'); if (id) setSelectedId(id); }, [params]);   // ?trade=<id> opens that trade
  useEffect(() => {   // the Dashboard's evening recap link (EVENING_NOTES_HREF): History, at the evening notes
    if (view && window.location.hash === `#${EVENING_NOTES_ANCHOR}`) document.getElementById(EVENING_NOTES_ANCHOR)?.scrollIntoView?.();
  }, [Boolean(view), tab]);   // eslint-disable-line react-hooks/exhaustive-deps
  // on History a picked trade opens with its own facts on Today, as the old page's list did
  const select = id => (tab === 'history' ? router.push(`/personal-trades?trade=${encodeURIComponent(id)}`) : setSelectedId(id));
  async function onSync() {
    setSyncMsg('');
    try { await sync(); setSyncMsg('Kite read asked for'); } catch (e) { setSyncMsg(`Sync could not run: ${e?.message || 'no answer'}`); }
  }
  return <TradesView view={view} loading={loading} error={error} now={now} selectedId={selectedId} onSelect={select} tab={tab}
    onSync={onSync} syncing={syncing} syncMsg={syncMsg} onSetPlan={setPlan} history={tab === 'history' ? history : null} schedule={schedule} />;
}

export default function TradesPage() {
  const access = useOwnerTradesAccess();
  if (access === 'owner') return <OwnerTrades />;
  return <main className={styles.scope} data-testid="personal-trades-private">
    {access === 'pending' ? <Loading label="Loading Trades" /> : <p className="ui-state" data-testid="owner-trades-private">{PRIVATE_LINE}</p>}
  </main>;
}
