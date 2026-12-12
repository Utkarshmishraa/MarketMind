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
import WhatChanged from '@/components/changes/WhatChanged';
import {PageLayout, Chip, markUpdating, UpdatingChip} from '@/components/ui';
import Loading from '@/components/ui/Loading';
import {useNow} from '@/components/ui/use-now';
import {useOwnerTradesAccess} from '@/lib/use-shell-status';
import {useShellSession} from '@/lib/shell-session';
import {PRIVATE_LINE} from '@/lib/owner-private.mjs';
import {sessionOf, totalsKpis} from '@/lib/trade-totals';
import {rowsOf, viewScope} from '@/lib/trades-view';
import {useAccountChoice} from '@/lib/account-choice';
import AccountSelector from '@/components/ui/AccountSelector';
import {useTradesView} from '@/hooks/useTradesView';
import TradesList from './TradesList';
import {shortContract} from './trades-words';
import {ClosedFile, OpenFile} from './TradeFile';
import {TargetsCard} from './OpenFacts';
import CarryCheck from './CarryCheck';   // T-3772: the carry check of the selected open position
import Results from './Results';
import {GttDays} from './GttPlan';
import Performance from './Performance';
import RecordByKind, {RECORD_TITLE} from './RecordByKind';   // T-3760: your record per kind of trade
import {historyCards, journalCards, useTradesHistory} from './history/history-cards';
import {useDataset, useServedSchedule} from '@/hooks/query-core';
import {extraKpis, oneCountTotals, shortKpiLabels} from './trades-extras';
import {DayNotes, advisoryPastDay, hasDayNotes} from './ListExtras';
import TradebookImport from './TradebookImport';
import PortfolioRisk from './PortfolioRisk';
import ScenarioCard, {SCENARIO_TITLE} from './ScenarioCard';
import YourDay, {YOUR_DAY_TITLE} from './YourDay';   // T-3769: the midday check-in and the post-market review of your day   // T-3771: what your open book would be worth after a chosen move
import EveningNotes from './EveningNotes';
import {TradeAlerts} from './history/DayAndAlerts';
import {EVENING_NOTES_ANCHOR, atEveningNotes} from './evening-notes';
import styles from './Trades.module.css';
import BookView from './BookView';   // T-3527: Trades > Strategies
import {DayReviewHistory} from './strategies/DayReview';
import PositionRecovery from './strategies/RecoveryCard';   // owner 15 Nov 2026: chance to recover by expiry
import {RECOVERY_TITLE} from './strategies/recovery-words';

/** Owner 21 Nov 2026: a card about your whole book (every open position, the day), not about the selected trade, says so in its name. */
export const BOOK_PREFIX = 'Your whole book';
const bookTitle = title => `${BOOK_PREFIX} · ${title}`;

// UI spec TO7 (16 Nov: ten "?" buttons, one beside each tile and chip): ONE "how to read this" per card; each tile's
// and chip's own note is its tooltip (hover or long-press)
export const POSITION_HELP = 'How to read this: P&L is from your entry, before charges. Stop is the one in force (yours, your Kite GTT, or the rule stop). '
  + 'Target is the next one not reached. The chips are the plan, time facts and your Kite GTT. Hold a tile or chip to read its note.';

// UI spec TO13 (16 Nov: on a phone 6 tiles and the advisory pushed the open trades below the first screen): the four
// tiles a phone needs first lead the strip: P&L, Today (Kite M2M), Open P&L, Won / lost; the rest follow.
// WP-1: KpiStrip's phone limit (show 4, the rest behind "More") folds the tail once it lands.
// T-4300 (live review 20 Nov 2026: the day's result after charges was behind '+2 more' on a phone): it is the second tile, Won / lost the fifth.
const PHONE_FIRST = ['today', 'after', 'm2m', 'open', 'wonlost'];
// T-4219 follow-up (live 19 Nov: Both showed no "Today after charges"): the strip draws at most layout.json kpiMax tiles,
// and under Both each account has its own, so the six that fit are each account's P&L from entry, its Kite M2M and its
// day after charges (the figure the owner reads), the Open P&L tiles after them; one account's order is unchanged.
const BOTH_FIRST = ['today', 'm2m', 'after', 'open', 'wonlost'];
export function phoneOrder(kpis) {
  const both = kpis.some(k => /^(today|m2m|after|open|week)-[a-z]+$/.test(String(k.id)));
  const first = both ? BOTH_FIRST : PHONE_FIRST;
  const rank = k => { const i = first.indexOf(String(k.id).replace(/-[a-z]+$/, '')); return i < 0 ? first.length : i; };
  return [...kpis].map((k, i) => [k, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([k]) => k);
}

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
export function tradesCards({view, selected, now, canTrack = false, history = null, schedule = null, tab = 'today'}) {
  const parts = view?.parts || {};
  if (tab === 'history') {
    // UI spec TH8 (16 Nov: a second tab row "Performance / Journal and evening notes" inside History): one grid, the
    // performance cards then the journal's
    const journal = journalCards({schedule, notes: <EveningNotes />, importer: <TradebookImport choices={view?.choices} />});
    const results = parts.results?.state === 'ok' ? parts.results.performance || null : null;
    const perf = history ? historyCards({history, fallback: results, schedule})
      : results ? [{id: 'performance', title: 'Performance · last 30 days', w: 2, body: <Performance perf={results} />}] : [];   // T-3284
    // T-3420: the system's shadow GTT plan vs your own exits, per day of closed trades
    const gtt = {id: 'gtt-vs', title: 'System GTT plan vs you', body: <GttDays part={parts.gtt} />};
    // T-3760: your own closed trades grouped by kind (every day the Tracker has), after charges; your record, not advice
    const record = {id: 'record-by-kind', title: RECORD_TITLE, w: 2, body: <RecordByKind />};
    return [{id: 'results', title: 'Last 30 days', body: <Results part={parts.results} />}, record,
      {id: 'ideas-day-review', title: 'Ideas raised this day', w: 2, body: <DayReviewHistory />}, gtt, ...perf, ...journal];
  }
  // UI spec TO6 (16 Nov: one card held the position, the ladder, the tiles and the events, 795 px in 538): an open
  // position is two cards, "Position now" and "Targets and stop" (the ladder)
  const open = selected?.kind === 'open';
  // owner 21 Nov 2026 (a closed BANKNIFTY file sat above cards about NIFTY and INDHOTEL): the selected trade's own cards lead
  // (`lead`, kept first by the page frame); every card about your whole book follows under its own name
  const file = selected
    ? {id: 'trade', title: open ? 'Position now' : 'Trade file', w: 2, lead: true, help: open ? POSITION_HELP : undefined,
      body: open ? <OpenFile row={selected.row} now={now} canTrack={canTrack} ladder={false} /> : <ClosedFile row={selected.row} now={now} />}
    : {id: 'trade', title: 'Trade file', w: 2, body: <p className="ui-state" data-testid="no-trade">No trade yet: pick one in the list when there is.</p>};
  const ladder = open ? [{id: 'targets', title: 'Targets and stop', lead: true, body: <TargetsCard row={selected.row} now={now} />}] : [];
  // T-3772: the carry check (gap tonight, events before the next open, decay to the open, your hold rule), once built
  const carry = open && selected.row.file?.carry_check ? [{id: 'carry', title: 'Carry check', lead: true,
    body: <CarryCheck read={selected.row.file.carry_check} />}] : [];
  // owner 7 Nov 2026: the Pullback read of the selected open position, labelled AI (the service's stored read only)
  // owner 13 Nov 2026: Alerts on your trades sits right below the Pullback read (was at the foot of the list)
  const alerts = {id: 'alerts', title: selected ? 'Alerts for this position' : bookTitle('Alerts on your trades'), body: <div data-testid="list-alerts">
    <TradeAlerts now={now} quiet={parts.quiet} positionId={selected?.row.id ?? null} /></div>};   // T-3922: + the quiet targets
  // T-3528: the whole book's risk (net Greeks, stress, margin, hedge effect), information only, under the alerts
  const risk = {id: 'portfolio-risk', title: bookTitle('Portfolio risk'), body: <PortfolioRisk />};
  // T-3771: your open book under a move, volatility change and days you choose (SIMULATED), right under the portfolio risk
  const scenario = {id: 'scenario', title: bookTitle(SCENARIO_TITLE), body: <ScenarioCard />};
  // T-3769: your own day against the plan MarketMind showed you: midday check-in, then the review after the close
  const day = {id: 'your-day', title: bookTitle(YOUR_DAY_TITLE), body: <YourDay />};
  // owner 15 Nov 2026: the chance to recover by expiry of the selected open position (owner's own read: the workbench)
  const recover = selected?.kind === 'open' && canTrack ? [{id: 'recovery', title: RECOVERY_TITLE, lead: true,
    body: <PositionRecovery positionId={selected.row.id} />}] : [];
  // UI spec TO12 (16 Nov: the re-entry fact was loose amber text above the list): the day's advisory lines, act now, first
  // T-4268: lines about an earlier session (before today's first read) are that day's note, not an act-now card for today
  const pastDay = advisoryPastDay(parts.notes);
  const advisories = hasDayNotes(parts.notes, now) ? [{id: 'advisories', title: bookTitle(pastDay ? `Advisories from ${pastDay}` : 'Today’s advisories'), urgency: pastDay ? 'info' : 'act',
    body: <DayNotes notes={parts.notes} now={now} />, footer: 'Advisory only: nothing is blocked'}] : [];
  // T-3755: what changed for your open positions (the position lines of the ideas service's feed), under the alerts; the owner's read
  const changes = canTrack ? [{id: 'what-changed', title: bookTitle('What changed'), chip: <Chip tone="info">Experimental</Chip>,
    body: <WhatChanged tier="position" now={now} focus={selected ? {positionId: selected.row.id, name: shortContract(selected.row.name)} : null} />}] : [];
  // the day's advisories are about your whole day, so with a trade selected they follow its cards; with none they lead (TO12)
  // owner 12 Dec 2026: Targets and stop first; with a selected position the visible cards are only about it, and the rest of the book is
  // one closed fold. Alerts on your other positions stay in that fold: selecting one position never removes another's alert from the page.
  const bookAlerts = {id: 'book-alerts', title: bookTitle('Alerts on your trades'), body: <TradeAlerts now={now} quiet={parts.quiet} />};
  const restOfBook = {id: 'book-rest', title: 'Rest of your book', body: <details data-testid="book-rest-fold">
    <summary>Other positions and your day</summary>
    {[...advisories, bookAlerts, ...changes, risk, scenario, day].map(c => <section key={c.id} data-testid={`book-rest-${c.id}`}>
      <h4 className={styles.subHead}>{c.title.replace(`${BOOK_PREFIX} · `, '')}</h4>{c.body}</section>)}
  </details>};
  return selected ? [...ladder, file, ...carry, ...recover, alerts, restOfBook]
    : [...advisories, file, alerts, ...changes, risk, scenario, day];
}

export function TradesView({view, loading, error, now, updating = false, selectedId, onSelect, onSync, syncing, syncMsg, canTrack = false, history = null, schedule = null,
  tab = 'today', filter = 'all', onFilter = null, sortByRisk = false, riskDay = null,
  seen = null, session = null}) {
  const all = selectable(view);
  const selected = all.find(s => s.row.id === selectedId) || all[0] || null;
  const parts = view?.parts || {};
  // owner 11 Nov 2026: the old Today strip's Won / lost, Given back, Rules broken and Room today beside the totals
  const kpis = phoneOrder([...shortKpiLabels(totalsKpis(oneCountTotals(parts.totals || null), {loading, builtAt: view?.builtAt || null})),
    ...(tab === 'today' ? extraKpis({totals: parts.totals?.state === 'ok' ? parts.totals : null, notes: parts.notes,
      open: rowsOf(parts.open), closed: rowsOf(parts.closed), riskDay, loading: !view && !error, sessionMode: session, scope: viewScope(view)}) : [])]);
  // T-3419: the one Kite account selector (A, B, Both) heads Today and History alike; drawn with two accounts only
  const selector = <AccountSelector choices={view?.choices} />;
  // T-4056: another account's first read keeps the last view on screen, every card marked Updating, until it answers
  const top = <>{selector}{updating ? <UpdatingChip title="Reading the chosen account" /> : null}</>;
  const label = tab === 'history' ? 'Trades · History' : view?.parts?.totals?.today?.is_today === false ? `Trades · ${view.parts.totals.today.label}` : 'Trades · Open';
  return <main className={styles.scope} data-testid="trades-page" data-tab={tab} data-view={tab === 'history' ? 'history' : 'trade'}>
    <h1 className="ui-sr">{label}</h1>
    <PageLayout label={label} kpis={kpis} top={(view?.choices || []).length > 1 ? top : null}
      list={<TradesList view={view} error={error} now={now} selectedId={selected?.row.id || null} onSelect={onSelect}
        onSync={onSync} syncing={syncing} syncMsg={syncMsg} tab={tab} filter={filter} onFilter={onFilter} sortByRisk={sortByRisk} seen={seen} riskDay={riskDay} />}
      cards={view ? tradesCards({view, selected, now, canTrack, history, schedule, tab}).map(c => markUpdating(c, updating, 'Reading the chosen account')) : error ? [{id: 'trade', title: 'Your trades', w: 2,
        body: <p className="ui-state" data-tone="act" data-testid="view-unreadable">Your trades could not be read: {error}</p>}] : undefined} />
  </main>;
}

function OwnerTrades() {
  const params = useSearchParams();
  const router = useRouter();
  const requestedTab = params?.get('tab');
  const tab = requestedTab === 'history' || requestedTab === 'day' ? 'history' : 'today';
  const now = useNow() ?? Date.now();
  const [account] = useAccountChoice();   // T-3419: the viewer's Kite account choice (default B, the main book)
  const {view, loading, error, sync, syncing, updating} = useTradesView(account);
  const history = useTradesHistory(tab === 'history', account);
  const schedule = useServedSchedule();
  const [selectedId, setSelectedId] = useState(null);
  const [syncMsg, setSyncMsg] = useState('');
  const [filter, setFilter] = useState('all');   // the old list's red chips (Rule broken / No stop)
  const sortByRisk = params?.get('sort') === 'risk';   // the header's open-risk link and the Desk's stop line
  const riskDay = useDataset('riskDay')?.data ?? null;   // the header's shared read (no read of its own): Room today
  const session = useShellSession();   // T-2856: the shell's one session answer (before-the-open words)
  useEffect(() => { const id = params?.get('trade'); if (id) setSelectedId(id); }, [params]);   // ?trade=<id> opens that trade
  useEffect(() => {   // the Dashboard's evening recap link (EVENING_NOTES_HREF): History, at the evening notes card
    if (view && atEveningNotes(window.location.hash)) document.getElementById(EVENING_NOTES_ANCHOR)?.scrollIntoView?.();
  }, [Boolean(view), tab]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // the old page's F key: the selected trade's chart link (nothing is read here until it opens)
    const onKey = e => {
      if ((e.key !== 'f' && e.key !== 'F') || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName || '')) return;
      document.querySelector('[data-chart-link="true"]')?.click();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const [seen, markSeen] = useReviewSeen(sessionOf(view?.parts?.totals));   // REVIEW READY (this browser only)
  // on History a picked trade opens with its own facts on Today, where the trade file lives
  const select = id => { markSeen(id); return tab === 'history' ? router.push(`/trades?trade=${encodeURIComponent(id)}`) : setSelectedId(id); };
  async function onSync() {
    setSyncMsg('');
    try { await sync(); setSyncMsg('Kite read asked for'); } catch (e) { setSyncMsg(`Sync could not run: ${e?.message || 'no answer'}`); }
  }
  return <TradesView view={view} loading={loading} error={error} updating={updating} now={now} selectedId={selectedId} onSelect={select} tab={tab}
    onSync={onSync} syncing={syncing} syncMsg={syncMsg} canTrack history={tab === 'history' ? history : null} schedule={schedule}
    filter={filter} onFilter={setFilter} sortByRisk={sortByRisk} riskDay={riskDay} seen={seen} session={session} />;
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
  if (access === 'owner') return params?.get('tab') === 'strategies' ? <BookView /> : <OwnerTrades />;
  return <main className={styles.scope} data-testid="personal-trades-private">
    {access === 'pending' ? <Loading label="Loading Trades" /> : <p className="ui-state" data-testid="owner-trades-private">{PRIVATE_LINE}</p>}
  </main>;
}
