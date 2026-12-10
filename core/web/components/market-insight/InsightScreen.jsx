'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { PageLayout, Chip } from '@/components/ui';
import CardGrid from '@/components/ui/CardGrid';
import { rankCards } from '@/lib/ui-core/page-frame';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import s from './InsightScreen.module.css';
import { plainLabel } from '@/lib/plain-words';
import { OiTable, QUESTION_VIEWS } from './Questions';
import { LEAD_LINES, LEAD_NOTE, changeLead, costLead, crowdingWords, nearPriceLead, nearPriceSignals, optionsKpis, roomLead, untradedNearPrice } from './options-model';
import { beforeOpenLine } from '@/lib/ui-core/empty-words';
import { DASH, isNum, lakhs, strike as fmtStrike } from './lib/format';
import { fixed, signedNumber } from '@/lib/ui-core/money.js';
import OiLadder from './OiLadder';
import { ChartDrawer, DrawerLauncher, GlossaryCard, MeaningLine, Term, TermNotes } from './parts';
import { checkNow } from './check-now';
import { firstClause, leadBullets } from '@/lib/lead-bullets';
import { CARD_MEANINGS, firstUses } from './page-words';
import { ivCardFact } from './lib/charts';
import { researchHref, symbolPicks } from './research-model';
import { indexName } from '@/lib/indices';
import { BIG_TABLES, CHART_AREA, CHART_ROWS, CHARTS, DEFAULT_CHARTS, DRAWERS, TOOLS, TOOL_ROWS, expiriesOf, servedExpiries, toggleChart, countsWords, lotsText, pcrWindows, requestPlan, shortDate, istClock } from './model';
import { insightScreenModel } from './screen-model';
import { OiSymbolBlock } from './OiAnalyticsTab';
import { INSIGHT_QUERIES, useDirectionReads, useInsight, useMarketInsight } from '@/hooks/useMarketInsight';
import { METER_NOTE, directionMeter, directionMeters } from './direction-meter';
import { DirectionDetail, DirectionMeters } from './DirectionMeters';
import { PageSpotContext, StaleAfterContext } from './ui';
import { OnScreenPolling } from './lib/poll-gate';
import { DECISION_SUPPORT, PROVIDER_NOTE, SYMBOLS, pairOf, pairSymbols, snapshotStamp } from './lib/labels';
import { useTestMode } from '@/hooks/useTestMode';
import {createLearnPreference} from '@/components/ui/learn-preference';
import dynamic from 'next/dynamic';
import Loading from '@/components/ui/Loading';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {istDateTimeLong, istDateWeekday} from '@/lib/ist-format';
import {useHeldChoice} from '@/lib/held-choice';
import {layoutPhase} from '@/lib/poll-cadence';
import {byUrgency, orderedSections} from '@/lib/urgency';
import {useShellSession} from '@/lib/shell-session';
import { readMark } from './lib/read-marks';
import { NOT_RECORDED, NOT_TRACKED, coverageLine, recordedSymbols, withServiceCoverage } from './lib/index-list';

/** T-3984: the one quiet line for an index whose option positions market-data does not record. */
/** T-4310 item 6: "No BANKEX options traded near the price on Thu 19 Nov." (the day only when the chain is a past session's). */
export function untradedWords(symbol, oi) {
  const day = oi?.last_session?.date || (oi?.source === 'KITE_LAST_SESSION' ? oi?.timestamp : '');
  const when = day ? istDateWeekday(`${String(day).slice(0, 10)}T12:00:00+05:30`) : '';
  return `No ${indexName(symbol)} options traded near the price${when ? ` on ${when}` : ''}.`;
}
export const notRecordedWords = symbol => `Option positions are not recorded for ${indexName(symbol)}.`;

// T-1655: a drawer's own panel is downloaded when that drawer first opens, not with the page (the cards above need none).
const panelLoading = () => <Loading label="Loading this view" />;
const AtmSignalsTable = dynamic(() => import('./AtmSignalsTable'), { loading: panelLoading });
const StrikeLabTab = dynamic(() => import('./StrikeLabTab'), { loading: panelLoading });
const SmartOiTab = dynamic(() => import('./SmartOiTab'), { loading: panelLoading });
const PriceVsOiTab = dynamic(() => import('./PriceVsOiTab'), { loading: panelLoading });
const OptionChartTab = dynamic(() => import('./OptionChartTab'), { loading: panelLoading });
const OptionConfluenceTab = dynamic(() => import('./OptionConfluenceTab'), { loading: panelLoading });
const ChainView = dynamic(() => import('./OptionChainTab').then(m => m.ChainView), { loading: panelLoading });

// T-1402 (T-1394 spec 6.4), T-2507 (design 8.2, "Where are option positions building?"): Options on the one-layout
// template: a KPI strip from ONE read of oi/analytics (Nearest strike with its expiry, Most put / call positions at, Puts vs
// calls · all recorded strikes, Straddle premium · nearest strike), the cards in urgency order (watch: Positions by strike with max pain and the
// spot marked, Change in positions today, Near-price signals; info: What this means, Easy to trade?, Find a contract) and
// the drawers (the chart and table drawers, Rules and reference). The index's day is the Dashboard's and its price the
// header's: not here. The research page's index picker and ?index= pick the index; deep links ?q=&strike=&view=pvo&date=&at=
// still work. T-2507 L: the research page's cards (past ideas, Ask) come in as `extraCards` and join THIS grid (one card
// flow per page: a second grid under this one left holes under the short columns).
// Read-only: every request is a GET through this app's relays; nothing here writes, sizes, approves or orders.
// T-1227: container = hooks/useMarketInsight (React Query) -> screen-model.js (mapper) -> InsightScreenView.

/** Drawer panels: created only when their drawer / question is open. Tests inject fixture-bound views. */
export const DEFAULT_RENDERERS = {
  lab: ({ symbols, session, now }) => <StrikeLabTab key={symbols.join('|')} symbols={symbols} session={session} now={now} />,
  smartOi: ({ symbol, session, now }) => <SmartOiTab initialSymbol={symbol} session={session} now={now} />,
  pvo: ({ symbol, session, now, pvo }) => <PriceVsOiTab key={symbol} initialSymbol={symbol} session={session} now={now} link={pvo && pvo.symbol === symbol ? pvo : null} />,
  optionChart: ({ request, atm, session, now, onOpenChart }) => <OptionChartTab request={request} atm={atm} session={session} now={now} onOpenChart={onOpenChart} />,
  confluence: ({ symbol, session, now, onOpenChart, compact = true, nearest = null }) => <OptionConfluenceTab key={symbol} initialSymbol={symbol} session={session} now={now} onOpenChart={onOpenChart} compact={compact} nearest={nearest} />,
  // T-1655: the page's own reads, drawn by panels whose code comes when their drawer opens
  // T-3979 / T-4052: the card shows the page's index (no index picker of its own); its tab choice stays when the index changes
  matrix: ({ symbol, atm, session, now, onOpenChart, indices = null, ivBasis = null }) => <AtmSignalsTable {...(atm || {})} session={session} now={now} onOpenChart={onOpenChart} symbol={symbol} indices={indices} ivBasis={ivBasis} compact />,
  chain: ({ symbol, symbols, setSymbol, chain, atm, session, now }) => <ChainView symbols={symbols} active={symbol} setActive={setSymbol} chain={chain || {}} atm={atm} session={session} now={now} compact />,
};

// the readings' "why" lines (were the context band's), now in the KPI drawers and the cards
const EXPIRY_WHY = 'Kite’s listed date; a holiday moves expiry to the trading day before. No auto roll.';
const PCR_WHY = 'Two windows; neither is a signal. High = put selling or put hedging.';
const WALLS_WHY = 'Most open positions and the runner-up: crowding, not support or resistance.';
const BUILDUP_WHY = 'Counts per side, ATM ±2, since the day’s first snapshot.';
const MAXPAIN_WHY = 'Max pain (◇): least total option value at expiry, ATM ±20. No evidence it pulls price.';

/**
 * T-4052 (owner 17 Nov 2026: choosing an index tab made the cards show and hide, so the page flickered): the reads the
 * page draws. A newly picked index's reads start empty (T-1145: never another index's rows under its name), so while its
 * option positions (the read every card waits for) have not answered, the page keeps drawing the last index that had an
 * answer, under that index's own name and marked updating; the moment the picked index answers (data or an error) its
 * reads are drawn. T-4056: the one rule of every page with a choice (lib/held-choice.ts); answered = the option
 * positions read has data or an error. Pure.
 */
export const oiAnswered = reads => Boolean(reads?.oi?.data || reads?.oi?.error);

/** Brings a card into view, first opening the "More readings" fold it sits in. -> false while it is not drawn yet. */
export function revealCard(id, doc = document) {
  const el = doc.querySelector(`[data-card="${id}"]`);
  if (!el) return false;
  const fold = el.closest?.('details');
  const show = () => el.scrollIntoView({ block: 'start' });
  if (fold && !fold.open) { fold.open = true; requestAnimationFrame(() => requestAnimationFrame(show)); } else show();   // the grid places its cards once shown
  return true;
}

const LEARN_KEY = 'marketmind.mi.v2.learn';
const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY, {enabledValue: '1', disabledValue: '0'});

export default function InsightScreen({ initial = {}, renderers = DEFAULT_RENDERERS, layoutToggle = null, find = null, extraCards = null, indices = null, index = null }) {
  const [symbol, setSymbol] = useState(initial.index || 'NIFTY');
  const [q, setQ] = useState(initial.q || (initial.strike ? 'q3' : 'q1'));
  const [strike, setStrike] = useState(initial.strike || null);
  // T-1666: the open chart drawers, oldest first (the app's one drawer shows the last; Back closes it). The drawer
  // stack decides: one opened from the page replaces the others (they are closed through onClose).
  const [drawers, setDrawers] = useState([]);
  const [chartRequest, setChartRequest] = useState(null);
  const [ui, setUi] = useState({ bandWhy: '', aWhy: false, term: '', learn: false, charts: DEFAULT_CHARTS });
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
  useEffect(() => { if (readLearn()) setUi(u => ({ ...u, learn: true })); }, []);
  // T-2561: the pending cards are inserted one frame after this tool mounts (in its own frame, beside nothing that moves),
  // never in the frame that replaces the loading placeholder with the KPI strip: there Chrome counted their appearance as
  // a layout shift (0.21 on a phone)
  const [drawPending, setDrawPending] = useState(false);
  useEffect(() => { const id = requestAnimationFrame(() => setDrawPending(true)); return () => cancelAnimationFrame(id); }, []);

  const plan = requestPlan({ q, drawers });
  const on = k => plan.has(k);

  // T-1139 (no flicker: an empty refresh keeps the same key's last good rows) lives in the hook; chain and decision are
  // read only while a question or drawer needs them.
  // T-1439 (first Options open took 5.4 s live): the page asked for eight reads at once (OI 135 KB, ATM ±2, option chain,
  // rule decision, smart money, context, lots, session) on a browser that runs six connections per origin beside the
  // shell's stream, and drew nothing until the slowest of OI / ATM / session answered. Now the KPI strip and ladder need
  // only the OI read; the chain, the rule decision and the OI-change flow (cards' drawers, not the first screen) start once
  // OI has answered, and each card says "loading" until its own read lands (the grid keeps its place: CLS 0).
  const [later, setLater] = useState(false);
  const fresh = useMarketInsight({ symbol, chainOn: on('market/option-chain') && later, decisionOn: on('signals/decision') && later, smartMoneyOn: later });
  // T-4052 (owner 17 Nov 2026: choosing an index made the cards show and hide, the page flickered): while the picked
  // index's first answer is on its way, the page keeps the last index it drew, marked as updating (lib/held-choice.ts)
  const view = useHeldChoice(symbol, fresh, oiAnswered(fresh));
  const reads = view.value, shownSymbol = view.choice;
  const { config, catalogue, session, oi, atm } = reads;
  const waiting = x => (later ? x : { ...x, loading: true });
  const smartMoney = waiting(reads.smartMoney), chain = waiting(reads.chain), decision = waiting(reads.decision);
  useEffect(() => { if (!later && (oi.data || oi.error)) setLater(true); }, [later, oi.data, oi.error]);
  const pvoShown = useRef(!initial.pvo);
  useEffect(() => {   // T-1062 / T-4052: an alert link brings the Price vs OI card into view once it is drawn
    if (pvoShown.current) return;
    if (revealCard(TOOL_ROWS.pvo)) pvoShown.current = true;
  });
  // T-996: the Direction by index card reads the four indices' rule decisions once the OI read has answered (T-1439)
  // owner 16 Nov 2026: every recorded index of the shared list (the four NSE ones while it is unread)
  const meterSymbols = indices ? recordedSymbols(indices) : SYMBOLS;
  const directionReads = useDirectionReads(meterSymbols, later);
  const direction = Object.fromEntries(meterSymbols.map(x => [x, waiting(directionReads[x])]));
  // T-3813: an index market-data answers "Not tracked" is not recorded on this page, whatever the config list says
  const served = useMemo(() => withServiceCoverage(indices, directionReads), [indices, directionReads]);
  // the header tabs (NIFTY · BANKNIFTY) and the other-index buttons both set ?index=; the page follows the URL
  // T-4052: the research page names its index (`index`, its ?symbol=); the tool follows it without being remounted
  const urlIndex = useSearchParams()?.get('index')?.toUpperCase() || null;
  const firstUrl = useRef(true);
  useEffect(() => {
    if (firstUrl.current) { firstUrl.current = false; return; }   // the first render already used `initial`
    const want = index || urlIndex || 'NIFTY';
    if (want !== symbol) { setSymbol(want); setStrike(null); setChartRequest(null); }
  }, [urlIndex, index]);   // eslint-disable-line react-hooks/exhaustive-deps

  const pickSymbol = useCallback(v => { setSymbol(v); setStrike(null); setChartRequest(null); setUi(u => ({ ...u, bandWhy: '' })); window.history.replaceState(null, '', v === 'NIFTY' ? '/option-chain' : `/option-chain?index=${v}`); }, []);
  const actions = useMemo(() => ({
    setQ: id => { setQ(id); setUi(u => ({ ...u, aWhy: false })); },
    setSymbol: pickSymbol,
    setStrike: v => { setStrike(v); setChartRequest(null); },
    // T-3663 / T-3681: a chart (CHART_ROWS) is never a popup: asking for it picks it in the chart area and brings the area into view
    // T-4052: Price vs OI and the Strike build-up lab are always-open cards (TOOL_ROWS): their buttons bring the card into view
    openDrawer: id => (CHART_ROWS[id] ? (setUi(u => ({ ...u, charts: toggleChart(u.charts, id, { only: true }) })), revealCard(CHART_AREA))
      : TOOL_ROWS[id] ? revealCard(TOOL_ROWS[id])
        : setDrawers(cur => [...cur.filter(x => x !== id), id])),
    toggleChart: id => setUi(u => ({ ...u, charts: toggleChart(u.charts, id) })),
    closeDrawer: id => setDrawers(cur => (id ? cur.filter(x => x !== id) : [])),
    // T-3663: the option chart is its own full-width row (no popup): a strike's chart button loads it there and brings it into view
    openChart: (sym, k, type) => { setSymbol(sym); setStrike({ strike: k, type }); setQ('q3'); setChartRequest({ symbol: sym, strike: k, optionType: type, at: Date.now() });
      setUi(u => ({ ...u, charts: toggleChart(u.charts, 'optionChart', { only: true }) }));
      requestAnimationFrame(() => revealCard(CHART_AREA)); },
    openTerm: id => setUi(u => ({ ...u, term: id })),
    closeTerm: () => setUi(u => ({ ...u, term: '' })),
    setBandWhy: id => setUi(u => ({ ...u, bandWhy: id })),
    toggleAWhy: () => setUi(u => ({ ...u, aWhy: !u.aWhy })),
    toggleLearn: () => setUi(u => { writeLearn(!u.learn); return { ...u, learn: !u.learn }; }),
    refresh: () => [config, catalogue, session, oi, atm, smartMoney, chain, decision].forEach(x => x.reload()),
  }), [pickSymbol, config, catalogue, session, oi, atm, smartMoney, chain, decision]);

  // The ONE shared stale limit: market_context.yaml stale_after_seconds via the config route. null until it is read
  // (or when it cannot be read): ages are shown, nothing is called LIVE without the limit.
  const staleAfter = typeof config.data?.stale_after_seconds === 'number' ? config.data.stale_after_seconds : null;
  // A stable request for the option chart drawer (OptionChartTab re-applies its request whenever the object changes).
  const strikeKey = strike ? `${strike.strike}${strike.type}` : '';
  const { status: testStatus } = useTestMode();   // 8 Oct: demo-flagged data only outside market hours
  // T-1145 (gate 23 Oct, t1145): the grid waits for the first OI / ATM / session answers (CLS 0), but it waited again on
  // every index switch (the new index's OI is a new query, so `pending` was true again): the cards were removed and
  // re-placed, and the ladder lost the last drawn index it shows, labelled, while the next one loads. Once placed, the grid
  // stays; a later load shows in the cards (the ladder says "loading BANKNIFTY…").
  const placed = useRef(false);
  // T-1439: the grid is placed once the OI answer is in (the KPIs and the ladder are drawn from it); the session card
  // holds its own box and says "loading" until its read lands. T-2582: the two ATM ±2 cards (Change in positions,
  // Near-price signals) hold boxes of their answer's size with the shared skeleton until the ATM read lands (3-4 s in a
  // session; T-2577 had made the whole grid wait for it).
  if (!placed.current && (oi.data || oi.error)) placed.current = true;
  const optionRequest = useMemo(() => chartRequest
    || (strike ? { symbol, strike: strike.strike, optionType: strike.type, at: 0 } : { symbol, strike: null, optionType: 'CE', at: 0 }),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [chartRequest, symbol, strikeKey]);
  return (
    <StaleAfterContext.Provider value={staleAfter}>
      <InsightScreenView {...{ q, strike, drawers, indices: served, chartRequest: optionRequest, ui, now, actions, renderers, staleAfter, layoutToggle, find, extraCards }} symbol={shownSymbol} symbols={pairSymbols(shownSymbol)} pair={pairOf(shownSymbol)}
        updating={shownSymbol !== symbol ? symbol : null} placed={placed.current} drawPending={drawPending} pvoLink={initial.pvo ? { ...initial.pvo, symbol: initial.index } : null}
        data={{ config, catalogue, session, oi, atm, smartMoney, chain, decision, direction }} testStatus={testStatus} />
    </StaleAfterContext.Provider>
  );
}

/**
 * Everything the page shows, from the polled queries (pure; the tests render the cards' contents with fixtures): the
 * shared ctx of the question views, the five KPIs and the cards with their urgency. `find`: the contract search (the
 * research page's), drawn in the Find a contract card.
 */
/** T-3637 (owner 15 Nov 2026: a text wall in a narrow column): the lean as the lead line, the next lines as at most a few
 *  short bullets (each line's first clause), every full sentence and the card's note behind 'more'. */
export function CheckNowFace({ check }) {
  const { lead, bullets } = leadBullets(check.lines);
  return <div data-testid="check-now" data-lean={check.lean || ''}>
    {lead ? <p className={s.checkLead} data-check={lead.id}>{firstClause(lead.text)}</p> : null}
    {bullets.length ? <ul className={s.checkLines}>{bullets.map(l => <li key={l.id} data-check={l.id}><b>{l.label}</b> {firstClause(l.text)}</li>)}</ul> : null}
    <details data-testid="check-now-more"><summary>more</summary>
      {check.lines.map(l => <p key={l.id} className={s.cardNote}><b>{l.label}:</b> {l.text}</p>)}
      <p className={s.cardNote}>{check.note}</p></details>
  </div>;
}

export function OptionReadError({read, what}) {
  const lastGood = read.data && read.at ? istDateTimeLong(read.at) : '';
  return <ErrorState title={`Could not read ${what}`}
    message={lastGood ? `Last good data: ${lastGood} IST.` : 'No successful read is available yet.'}
    action={typeof read.reload === 'function' ? <button type="button" className="ui-btn" onClick={() => read.reload()}>Retry</button> : null} />;
}

/** A read that has not answered yet (T-2561: the reads that wait for the OI answer, while it is pending). */
const PENDING_READ = Object.freeze({ data: null, error: '', loading: true });

export function optionsScreen({ symbol, symbols, pair, q, strike, ui, now, actions, renderers = DEFAULT_RENDERERS, data, staleAfter = null, testStatus = null, pvoLink = null, placed = false, find = null, drawPending = true, shellSession = null, indices = null }) {
  // T-2561: until the OI read has answered the grid shows every card with its title and its loading state (the ladder's
  // own, the ATM ±2 cards' reserved skeletons, the shared Loading); the ATM ±2 and quotes reads have not answered either,
  // so their cards say loading, never "no rows"
  const pending = !placed && Boolean(data.oi) && !(data.oi.data || data.oi.error);
  if (pending) data = { ...data, atm: PENDING_READ, chain: PENDING_READ };
  const { sess, cfg, entry, lotSize, frozen, baselineText, useLastSessionOi, windowText, expiry, walls, source, demoView, optionDated } =
    insightScreenModel({ data, symbol, testStatus });
  const mainQuery = id => ({ q1: data.oi, q2: data.atm, q3: data.chain, q4: data.atm, ref: data.decision }[id]);
  const ctx = { symbol, symbols, pair, session: sess, now, staleAfter, config: cfg, data, entry, lotSize, walls, pvoLink, indices,
    frozen, expiry, baselineText, useLastSessionOi, windowText, strike, learn: ui.learn, aWhy: ui.aWhy, actions, renderers, mainQuery };
  const oi = data.oi?.data || null;
  const closed = Boolean(sess && sess.is_market_open === false);
  const withheld = demoView.show ? '' : demoView.empty || 'demo data is withheld in market hours';
  const pcrW = pcrWindows(entry, oi);
  const spot = frozen.frozen ? null : oi?.spot_price;
  const pts = v => (isNum(v) && isNum(spot) ? `${signedNumber(Math.round(v - spot), 0)} pts from spot` : 'distance n/a');
  const wallLine = w => (w ? `${fmtStrike(w.strike)}: ${lakhs(w.oi)} units (${lotsText(w.oi, lotSize)}), runner-up ${fmtStrike(w.runnerUp)}, margin ${w.margin ?? DASH}%${w.weak ? ' (weak, untested)' : ''} · ${frozen.frozen ? 'distance n/a (spot frozen)' : pts(w.strike)}` : 'not read');
  const DETAIL = {
    atm: <div data-testid="expiry-detail">
      <p>Expiry {expiry.known ? expiry.label : `not available: ${expiry.reason}`}{expiry.isExpiryDay ? ` · Expiry day · settles ${cfg?.schedule?.expiry_instant || 'at the index close'}` : ''}.</p>
      {expiry.known ? <p>{expiry.sessionsLeft !== null ? `${expiry.sessionsLeft} trading sessions incl. today.` : `Sessions left n/a (${expiry.holidaysReason}).`}</p> : null}
      {expiry.shift ? <p>Holiday shift: {expiry.shift.label} is a holiday · expires {expiry.label}</p> : null}
      {expiry.next ? <p>Next series {expiry.next.label}.</p> : null}
      <p>{EXPIRY_WHY}</p>
    </div>,
    puts: <p>Put {wallLine(walls?.put)}. {WALLS_WHY}</p>,
    calls: <p>Call {wallLine(walls?.call)}. {WALLS_WHY}</p>,
    pcr: <p>{fixed(pcrW.corridor, 2)} puts per call over {pcrW.corridorWords}; {fixed(pcrW.recorded, 2)} over {pcrW.recordedWords}. {PCR_WHY}</p>,
  };
  const kpis = optionsKpis({ symbol, oiQuery: data.oi, staleAfter, closed, expiry, withheld })
    .map(k => (DETAIL[k.id] ? { ...k, detail: <>{DETAIL[k.id]}{k.detail ? <p>{k.detail}</p> : null}</> } : k));
  const age = oi?.timestamp ? { asOf: oi.timestamp, staleAfterS: staleAfter ?? undefined, closed } : {};
  const atmStamp = data.atm?.data?.timestamp || data.atm?.data?.as_of || null;
  const atmAge = atmStamp ? { asOf: atmStamp, staleAfterS: staleAfter ?? undefined, closed } : {};
  const words = crowdingWords(oi);
  const near = nearPriceSignals(entry, oi);
  // T-3218 (owner 7 Nov 2026): each reading card's face is ONE plain line for a call or put buyer (options-model.js); the
  // reasoning and the raw numbers are the card's drawer (its title)
  const chainData = data.chain?.data || null;
  const meters = data.direction ? directionMeters(data.direction, indices) : null;
  const leads = {
    signals: nearPriceLead(near, { closed, mark: readMark(entry, oi) }),   // T-3980: no lean from old quotes or an untraded chain
    change: changeLead(entry, { since: windowText, closed }),
    means: roomLead(oi, { spot }),
    iv: costLead(chainData, { contract: strike, lotSize, waiting: beforeOpenLine(shellSession, 'traded option prices'), mark: readMark(chainData, oi) }),
  };
  const chainAge = chainData?.timestamp ? { asOf: chainData.timestamp, staleAfterS: staleAfter ?? undefined, closed } : {};
  // T-3403 (owner 12 Nov 2026: the page was not understood): the first card answers, in four plain lines with their
  // numbers, which way the index leans, how strong, which levels matter and what options cost now (check-now.js); every
  // figure is one of this page's reads (this index's direction score, the near-price lean, the option positions, the chain)
  const meter = meters?.find(m => m.symbol === symbol && m.score !== null)
    || (data.decision?.data ? directionMeter(symbol, data.decision) : null);
  const ivNow = ivCardFact(chainData).value;
  const check = oi ? checkNow({ name: indexName(symbol), meter, near: leads.signals, oi, spot, expiry, iv: ivNow && ivNow !== '—' ? ivNow : '', closed }) : null;
  // T-2582 / T-2561: one reserved box per lead (the line, its loading lines or its message), so a read landing moves nothing
  const leadBox = (id, lead, { loading = '', empty = null } = {}) => (
    <div className={s.leadBox} data-reserved-lines={LEAD_LINES} data-lead-card={id}>
      {lead ? <p className={s.cardLead} data-lead={id}>{lead.text}</p> : loading ? <Loading label={loading} lines={LEAD_LINES} /> : empty}
    </div>);
  const leadDetail = lead => (lead ? <><p className={s.cardLead}>{lead.text}</p><p className="ui-state">{LEAD_NOTE}</p></> : null);
  const atmLoading = !entry && data.atm?.loading ? `Loading the ATM ±2 rows for ${indexName(symbol)}…` : '';
  // T-1394 6.4: the old banners are chips on the card they describe (one word; the detail is that card's drawer)
  const chips = [
    optionDated ? <Chip key="dated" tone="info">Dated {shortDate(optionDated)}</Chip> : null,
    frozen.frozen ? <Chip key="frozen" tone="act">Spot frozen</Chip> : null,
    <span key="src" className="ui-chip" data-testid="market-insight-source" title={PROVIDER_NOTE}>{source ? (closed && /LIVE/i.test(String(source)) ? 'Recorded data' : plainLabel(String(source))) : 'source not read'}</span>,   // honest label: a closed market is recorded data, never LIVE
  ].filter(Boolean);
  const notices = <>
    {cfg === null && data.config && !data.config.loading ? <p className="ui-state" data-kind="stale">Freshness limit could not be read: ages shown, nothing labelled live.</p> : null}
    {cfg?.problems?.length ? <p className="ui-state" data-kind="stale" title={cfg.problems.join('; ')}>Some settings need attention ({cfg.problems.length} {cfg.problems.length === 1 ? 'issue' : 'issues'}).</p> : null}
    {frozen.frozen ? <p className="ui-state" data-kind="stale">{frozen.text} Spot values n/a now.{frozen.settles ? ` ${frozen.settles}` : ''} No live {indexName(symbol)} futures proxy.</p> : null}
    {expiry.isExpiryDay ? <><p className="ui-state">Expiry day: settles {cfg?.schedule?.expiry_instant || 'at the close'} · {expiry.next ? `next series ${expiry.next.label}` : 'next series not loaded'}</p><p className="ui-state">IV and theta unstable (under 1 day left) · no auto roll</p></> : null}
    {optionDated ? <p className="ui-state">Dated: option data from {shortDate(optionDated)}, not today</p> : null}
  </>;
  const view = id => { const V = QUESTION_VIEWS[id]; return <div className={s.cardQ} data-question={id}><V ctx={ctx} /></div>; };
  // the near-price signals card: the lean in one line on the face; every signal line is its drawer's
  const signalsBody = leadBox('signals', leads.signals, { loading: near ? '' : atmLoading,
    empty: near
      ? <div data-testid="near-price-none"><EmptyState title={`No new or closing positions near the price yet (${near.strikes} strikes read).`} reason="Changes appear when the next recorded snapshot contains new or closing positions." today /></div>
      : <div data-testid="near-price-pending"><EmptyState state="unavailable" title={data.atm?.error ? `Could not load the ATM ±2 rows for ${indexName(symbol)}.` : `No near-price option rows for ${indexName(symbol)} yet.`} reason="This card fills when the selected index has a recorded option snapshot." today /></div> });
  const signalLines = near?.lines.length
    ? <ul className={s.cardSignals} data-testid="near-price">{near.lines.map(l => <li key={l.key} data-leg={l.leg} title={l.text}>{l.text}</li>)}</ul> : null;
  // T-2561: Find a contract keeps its urgency (and so its place) until both reads it depends on have answered: the
  // contract settings and the catalogue; a read the caller does not pass counts as answered
  const answered = read => !read || Boolean(read.data || read.error || (read.loading === false && 'data' in read));
  const findAct = answered(data.config) && answered(data.catalogue)
    && Boolean(cfg?.problems?.length || (cfg === null && data.config && !data.config.loading));
  // T-3984 (live 17 Nov 2026: NIFTY Next 50 and SENSEX 50 showed four red "Could not read option positions · Retry"
  // Act-now cards): market-data answers an index it does not record 404 "Not tracked for this index"; that is not a
  // failed read but a fact, said once and quietly, with no Retry, no urgency and no tables of other reads
  const untracked = NOT_TRACKED.test(String(data.oi?.error?.message || data.oi?.error || ''));
  const cards = pending && !drawPending ? [] : untracked ? [
    { id: 'notrecorded', title: 'Option positions', urgency: 'info', calm: true, w: 3,
      // T-4191 (live 19 Nov 2026: no way to pick another index on this page): the index choice stays on the page
      body: <><p className="ui-state" data-testid="not-recorded">{notRecordedWords(symbol)}</p><IndexPicks symbol={symbol} indices={indices} /></> },
  ] : !demoView.show && !pending ? [
    { id: 'nolive', title: 'No live data', w: 3, body: <div data-testid="no-live-data"><EmptyState state="unavailable" title="No live data" reason={String(demoView.empty || '').replace(/^No live data:\s*/i, '')} /></div> },
  ] : [
    // T-3403: What to check now leads the page (act, but calm: it ranks first and asks for no action of its own)
    { id: 'check', title: 'What to check now', urgency: 'act', calm: true, ...age,
      face: check ? check.lines.map(l => `${l.label} ${l.text}`).join(' ') : '',
      body: check ? <CheckNowFace check={check} />
        : leadBox('check', null, { loading: pending || data.oi?.loading ? 'Loading the option positions' : '',
          empty: <EmptyState state="waiting" what="the option positions read" reason="This card is drawn from the option positions, the direction score and the option chain." /> }),
      detail: check ? <div data-testid="check-now-detail">
        {check.lines.map(l => <p key={l.id}><b>{l.label}:</b> {l.text}</p>)}
        <p className="ui-state">Lean: Direction by index and Near-price signals.</p>
        <p className="ui-state">Strength: Near-price signals and puts vs calls near the price.</p>
        <p className="ui-state">Levels: Positions by strike (most calls, most puts, max pain).</p>
        <p className="ui-state">Buying options: the key figures and Volatility by strike.</p>
        <p className="ui-state">{METER_NOTE}</p><p className="ui-state">{LEAD_NOTE}</p><p className="ui-state">{DECISION_SUPPORT}</p>
      </div> : null },
    // T-2561: no chip while OI is pending (the source chip's words change when it lands and, right-aligned, moved)
    { id: 'ladder', title: 'Positions by strike', urgency: frozen.frozen ? 'act' : 'watch', ...age, chip: chips.length && !pending ? <>{chips}</> : null,
      // the words the ladder draws (OiLadder): the crowded strikes, units and lots, the legend
      face: 'Most call positions · Most put positions · lakh units and lots · runner-up · least paid out at expiry · nearest · price',
      // T-4310 item 6 (live 20 Nov: BANKEX drew 21 empty strike bars): a chain nobody traded near the price is one sentence
      body: untradedNearPrice(oi) ? <p className="ui-state" data-testid="ladder-untraded">{untradedWords(symbol, oi)}</p> : <OiLadder ctx={ctx} />,
      detail: <>{notices}<p className="ui-state">{isNum(oi?.max_pain) ? `Max pain ${fmtStrike(oi.max_pain)} · ${frozen.frozen ? 'distance n/a' : pts(oi.max_pain)}` : 'Max pain: not read'}</p><p className="ui-state">{MAXPAIN_WHY}</p><OiTable ctx={ctx} /></> },
    // T-3218: the face is one line (how calls and puts near the price changed); the strike rows, counts and mirror bars
    // are the drawer's
    { id: 'change', title: 'Change in positions today', urgency: 'watch', ...atmAge, face: leads.change?.text || '',
      body: leadBox('change', leads.change, { loading: atmLoading,
        empty: <EmptyState title="No option facts for this index yet" reason="This card fills when the selected index read includes its option facts." today /> }),
      detail: <>{leadDetail(leads.change)}{view('q2')}</> },
    // T-2507 (design 8.2) / T-3218: the face is the lean near the price in one line; the signal lines in plain words from
    // lib/option-context ("Calls being written at 25,050"), the corridor ratio and the class codes are the drawer's
    { id: 'signals', title: 'Near-price signals', urgency: leads.signals && leads.signals.lean !== 'mixed' ? 'watch' : 'info', ...atmAge, body: signalsBody,
      face: leads.signals?.text || (near ? 'No new or closing positions near the price yet' : ''),
      detail: near ? <>{leadDetail(leads.signals)}{signalLines}<p className="ui-state">{near.pcr !== null ? `Puts vs calls (ATM ±2): ${near.pcr}. ` : ''}{windowText}</p><p className="ui-state">Calls: {countsWords(near.counts.ce)} · Puts: {countsWords(near.counts.pe)}</p><p className="ui-state">{BUILDUP_WHY}</p><p className="ui-state">Written = sold to open · bought = bought to open · bought back = covering · sold off = unwinding</p></> : null },
    // T-996: the direction meter per index from the service's rule decision; information only (untested), so never watch
    ...(meters ? [{ id: 'direction', title: 'Direction by index', urgency: 'info', face: `${meters.map(m => `${m.name} ${m.word} ${m.agreement || m.reason}`).join(' · ')} ${METER_NOTE}`,
      body: <DirectionMeters meters={meters} />, detail: <DirectionDetail meters={meters} /> }] : []),
    // T-2507 L / T-3218: the face is one line, how far the index is from the most crowded put and call strikes (the strikes
    // and puts vs calls are KPI tiles), so the gap, the figures behind them (largest put / call, max pain, the windows,
    // change by strike) and the caveat are this card's drawer, never its face
    { id: 'means', title: 'What this means', urgency: 'info', ...age, face: leads.means?.text || '',
      body: leadBox('means', leads.means, { loading: pending ? 'Loading the option positions' : '',
        empty: <EmptyState state="waiting" what="the option positions read" reason="This card is drawn from the largest put and call positions." /> }),
      detail: <>{leadDetail(leads.means)}{words ? <p className="ui-state">{words.lead} {words.more} {words.caveat}</p> : null}{view('q1')}</> },
    // Part 9 (owner 4 Nov 2026): the "Easy to trade?" liquidity comparison is removed; the card keeps the premium and the
    // model IV by strike (the entry-quality liquidity checks stay in the ideas service and in Ideas). T-3218: the face is
    // what the contract last traded at, per lot, and its volatility in one line; the smile and the facts are the drawer's
    { id: 'iv', title: 'Volatility by strike', urgency: 'info', ...chainAge, face: leads.iv?.text || '',
      body: leadBox('iv', leads.iv, { loading: data.chain?.loading && !chainData ? `Loading the option chain for ${indexName(symbol)}…` : '',
        empty: <EmptyState state="unavailable" title={`No option quotes for ${indexName(symbol)} yet.`} reason="This card fills when the selected index's option chain is read." today /> }),
      detail: <>{leadDetail(leads.iv)}{view('q3')}</> },
    // T-2507 (design 8.2) / T-2507 L: the contract search, three tools in plain words and the rest behind "More tools"
    // (the index is picked once, above the page: NIFTY · BANK NIFTY · FIN NIFTY · MIDCAP)
    { id: 'find', title: 'Find a contract', urgency: findAct ? 'act' : 'info',
      chip: findAct ? <Chip tone="act">Settings</Chip> : null,
      face: `${[...TOOLS.main.map(id => DRAWERS[id].short || DRAWERS[id].title)].join(' · ')} · More tools · Kite-derived · ${DECISION_SUPPORT}`,
      body: <div className={s.cardTools} data-testid="mi-tools">
        {find}
        <span className={s.cardLaunchers}>{TOOLS.main.map(id => <DrawerLauncher key={id} id={id} onOpen={actions.openDrawer} />)}</span>
        <details className={s.moreTools} data-tools-more="">
          <summary>More tools</summary>
          <span className={s.cardLaunchers}>{TOOLS.more.map(id => <DrawerLauncher key={id} id={id} onOpen={actions.openDrawer} />)}</span>
        </details>
        <p className={s.cardNote} data-index-coverage="">{coverageLine(indices)}</p>
        <p className={s.cardNote}><Term id="kite" onOpen={actions.openTerm}>Kite-derived</Term> · {DECISION_SUPPORT}</p>
      </div>,
      detail: <>{notices}<p>{PROVIDER_NOTE}</p><p>OI in units and lots · every PCR names its strike window · same stale limit as Ideas</p><p>Context only: no gate or approval counts it.</p><p>{DECISION_SUPPORT}</p></> },
  ];

  const cardReads = {check: ['oi'], ladder: ['oi'], change: ['atm'], signals: ['atm'], means: ['oi'], iv: ['chain'], find: ['config', 'catalogue'], nolive: ['oi']};
  const readNames = {oi: 'option positions', atm: 'near-price option rows', chain: 'option quotes', config: 'contract settings', catalogue: 'the contract catalogue'};
  return { ctx, kpis, untracked, cards: cards.map(card => {
    const failures = (cardReads[card.id] || []).filter(key => data[key]?.error);
    if (!failures.length) return explained({urgency: 'info', ...card});
    const errors = failures.map(key => <OptionReadError key={key} read={data[key]} what={readNames[key]} />);
    const body = ['check', 'change', 'signals', 'means', 'iv'].includes(card.id) ? <div className={s.leadBox} data-reserved-lines={LEAD_LINES}>{errors}</div> : <>{errors}</>;
    return explained({...card, urgency: 'act', calm: false, body, face: ''});
  }), demoView };
}

/** T-3403: a card with its "what this means for you" line first under its title, its long explanation as its help (the
 *  top of its drawer and the page's card guide) and `face`, the words its face says (meaning first) for the jargon notes. */
export function explained(card) {
  const m = CARD_MEANINGS[card.id];
  if (!m) return card;
  return {...card, help: card.help || m.help, face: [m.meaning, card.face].filter(Boolean).join(' '),
    body: <><MeaningLine id={card.id} />{card.body}</>};
}

/** T-3403: in the page's reading order, the first card to say an option term explains it in one plain line (its glossary
 *  `short`), under its face; a later card never repeats it. Cards without `face` (the research cards) say their meaning. */
export function withTermNotes(cards) {
  const uses = firstUses(cards.map(c => ({id: c.id, faceText: c.face ?? CARD_MEANINGS[c.id]?.meaning ?? ''})));
  return cards.map(c => (uses[c.id] ? {...c, body: <>{c.body}<TermNotes ids={uses[c.id]} /></>} : c));
}

/**
 * T-2507 L: the page's ONE grid: the options cards in the phase order, then the research page's cards (past ideas, Ask)
 * once the options cards are placed (never before, so nothing they hold moves when the options cards arrive), all in the
 * one urgency order (stable: the configured order within a level).
 */
export function gridCards(cards, extraCards, phase) {
  const optionCards = orderedSections('options', phase, cards, card => card.urgency);
  return cards.length && extraCards?.length ? byUrgency([...optionCards, ...extraCards], card => card.urgency || 'info') : optionCards;
}

/**
 * T-2621: the grid keeps the card order it was first drawn in while it holds the same cards. A read that answers after
 * the cards are drawn can change a card's urgency (the contract catalogue's error makes Find a contract "act", the ATM ±2
 * rows make Near-price signals "watch"); re-sorting then moved every card across the columns (CLS 0.189 at 1366 px when
 * the catalogue's 503 landed late). Now the change shows on the card (its urgency cue, chip and body) and the card stays
 * where it is (T-1145: once placed, the grid stays). A different card set (No live data, the research cards joining) is
 * a new grid and takes the urgency order afresh. `placedIds`: the ids as drawn (null before the first draw). Returns the
 * cards to draw and their ids.
 */
export function keepCardOrder(placedIds, cards) {
  const ids = cards.map(c => c.id);
  const same = Array.isArray(placedIds) && placedIds.length === ids.length && ids.every(id => placedIds.includes(id));
  if (!same) return { ids, cards };
  const byId = new Map(cards.map(c => [c.id, c]));
  return { ids: placedIds, cards: placedIds.map(id => byId.get(id)) };
}

/** Pure render of the page from the polled queries. */
export function InsightScreenView(props) {
  const { symbol, drawer = null, drawers = null, chartRequest = null, ui, actions, layoutToggle = null, extraCards = null, indices = null, updating = null } = props;
  const openDrawers = drawers || (drawer ? [drawer] : []);
  const shellSession = useShellSession();
  const { ctx, kpis, cards, demoView, untracked } = optionsScreen({ ...props, shellSession });
  const drawnOrder = useRef(null);
  // owner 9 Dec 2026 (the page did not say where to look): the verdict ("What to check now") is not one card of the balanced
  // grid, where the column fit could place it third; it is the band right under the key figures, and the grid holds the rest
  const verdict = cards.find(c => c.id === 'check') || null;
  const kept = keepCardOrder(drawnOrder.current, gridCards(cards.filter(c => c !== verdict), extraCards, layoutPhase(shellSession)));
  if (kept.cards.length) drawnOrder.current = kept.ids;
  // T-3663 / T-3681: the chart area follows every card as a full-width row (layout.json grid.fullRow), once the grid is placed
  const tablesOn = kept.cards.length > 0 && !untracked;   // T-3984: an index market-data does not record has no tables or charts
  // T-4052: Price vs OI and the Strike build-up lab follow the chart area as always-open full-width cards
  const orderedCards = [...withTermNotes(kept.cards), ...(tablesOn ? [...chartRows(ctx, chartRequest, ui.charts, actions.toggleChart), ...toolRows(ctx)] : [])];
  return (
    <main className={`${s.scope} ${s.optionsPage}`} data-layout="market-insight" data-testid="market-insight-screen" data-symbol={symbol}
      data-updating={updating || undefined} aria-busy={updating ? 'true' : undefined}>
      <h1 className="ui-sr">Option chain · {indexName(symbol)}</h1>
      {layoutToggle}
      {demoView.label ? <span className="ui-sr">{demoView.label}</span> : null}
      {/* T-1666: the chart drawers are drawn in the page's one drawer: a chart opened from a card's drawer stacks on it */}
      {/* T-4052: one label for every index, so the cards keep one order and one place whichever index is shown */}
      <PageSpotContext.Provider value={{ symbol, spot: ctx.frozen?.frozen || !isNum(ctx.data.oi?.data?.spot_price) ? null : ctx.data.oi.data.spot_price, at: ctx.data.oi?.data?.timestamp || null }}>
      {/* owner 9 Dec 2026 (a user does not know what to look at): the key figures, then the one verdict, then the chain;
          every other reading is one press away. A page with no verdict (not recorded, no live data) shows its card open. */}
      <PageLayout label="Option chain" kpis={kpis} top={<><ShownLine symbol={symbol} updating={updating} oi={ctx.data.oi?.data} />{verdict ? <VerdictBand card={verdict} /> : null}</>}
        drawers={Object.keys(DRAWERS).filter(id => !CHART_ROWS[id] && !TOOL_ROWS[id]).map(id => (
        <ChartDrawer key={id} id={id} open={openDrawers.includes(id)} onClose={() => actions.closeDrawer(id)}>
          {() => drawerBody(id, ctx, chartRequest)}
        </ChartDrawer>
      ))}>
        <Readings cards={orderedCards} fold={Boolean(verdict)} />
        {tablesOn ? <TablesSection ctx={ctx} indices={indices} /> : null}
      </PageLayout>
      </PageSpotContext.Provider>
      {ui.term ? <GlossaryCard id={ui.term} onClose={actions.closeTerm} /> : null}
    </main>
  );
}

/** The secondary cards: folded under one line (which says when one of them could not be read or asks for action), so the
 *  chain follows the verdict; unfolded when the page has no verdict. */
export function Readings({ cards, fold = true }) {
  if (!cards.length) return null;
  const grid = <CardGrid cards={rankCards(cards)} label="Option chain: cards" />;
  if (!fold) return grid;
  const act = cards.filter(c => c.urgency === 'act').map(c => c.title);
  return (
    <details className={s.readings} data-testid="option-readings">
      <summary>More readings, charts and contract search{act.length ? <span data-tone="act"> · check: {act.join(', ')}</span> : null}</summary>
      {grid}
    </details>
  );
}

/** The page's first answer, full width under the key figures: the lean, its strength, the levels and what options cost, then
 *  (collapsed) how they are worked out. The card's own body and detail, so an error or a loading state shows here too. */
export function VerdictBand({ card }) {
  return (
    <section className={`ui-card ${s.verdict}`} data-testid="option-verdict" data-urgency={card.urgency} aria-label={card.title}>
      <header className="ui-card-head"><h2 className="ui-card-title">{card.title}</h2></header>
      <div className="ui-card-body">
        {card.body}
        {card.detail ? <details className={s.verdictWhy}><summary>How this is worked out</summary>{card.detail}</details> : null}
      </div>
    </section>
  );
}

/** One big table's body: the full chain (calls left, strike in the middle, puts right, the ATM row marked), every
 *  strike near the price, or where readings agree. */
export function bigTableBody(id, ctx) {
  const { symbol, symbols, session, now, data, renderers, actions } = ctx;
  if (id === 'chain') return renderers.chain({ symbol, symbols, setSymbol: actions.setSymbol, chain: data.chain, atm: data.atm, session, now });
  if (id === 'matrix') return renderers.matrix({ symbol, atm: data.atm, session, now, onOpenChart: actions.openChart, indices: ctx.indices || null, ivBasis: data.chain?.data?.iv_basis || null });
  if (id === 'confluence') return renderers.confluence({ symbol, session, now, onOpenChart: actions.openChart, compact: true, nearest: ctx.nearest || null });
  return null;
}

/** The full chain of a picked expiry (not the nearest): its own read, so the cards keep the nearest expiry's chain. */
function ExpiryChain({ ctx, expiry }) {
  const chain = useInsight(INSIGHT_QUERIES.chain(ctx.symbol, true, expiry));
  return bigTableBody('chain', { ...ctx, data: { ...ctx.data, chain } });
}

/**
 * T-3995 / T-4191: the one index choice of the page: every index of the one list in its order, the shown one pressed; one
 * without recorded option data stays in the row, disabled and labelled, never dropped. Drawn in the tables header and,
 * for an index market-data does not record, under its one quiet line (that page has no tables).
 */
export function IndexPicks({ symbol, indices = null }) {
  const picks = symbolPicks({ indices }).indices;
  return (
    <div role="group" aria-label="Index" className={s.tablesPicks}>
      {picks.map(i => (i.recorded
        ? <Link key={i.symbol} href={researchHref(i.symbol, indices)} scroll={false} className="ui-btn" data-index={i.symbol} data-recorded="yes"
          aria-current={i.symbol === symbol ? 'page' : undefined} data-pressed={i.symbol === symbol ? 'yes' : undefined}>{i.label}</Link>
        : <button key={i.symbol} type="button" className="ui-btn" data-index={i.symbol} data-recorded="no" disabled
          title={`${i.label}: option data not recorded`}>{i.label} · {NOT_RECORDED.toLowerCase()}</button>
      ))}
    </div>
  );
}

/**
 * Owner 16 Nov 2026: the big tables (BIG_TABLES: the full option chain, every strike near the price, where readings
 * agree) in ONE fixed section after every card, always shown, nothing to open and never a popup. The index and expiry
 * pickers sit in its header, which stays in view (sticky) while the tables scroll by; each table scrolls inside its own
 * bounded box with its header row in view; on a phone every table is the shared table's stacked rows (T-3793).
 * LAYOUT EXCEPTION (owner 16 Nov 2026, asked for by the owner themself): this section spans the full page width, an
 * explicit exception to the card grid; it is marked data-full-width for the layout. Do not fold it into the grid. Shared
 * card classes only (ui-card, ui-card-head, ui-card-title, ui-card-body, ui-btn, ui-state); its CSS module holds only the
 * sticky header and the scroll boxes. T-4052: each table is a full-width row of the section, one under the other (two
 * side by side left the shorter one's half empty).
 */
export function TablesSection({ ctx, indices = null }) {
  const { symbol, data } = ctx;
  // T-3983 (live 17 Nov 2026: SENSEX, BANKEX and NIFTY FPI 150 had no expiry choice): the catalogue's list, else the
  // expiries the served chain names for this index
  const fromCatalogue = expiriesOf(data.catalogue?.data, symbol);
  const expiries = fromCatalogue.length ? fromCatalogue : servedExpiries(data.chain?.data, symbol);
  const nearest = expiries[0] || data.chain?.data?.expiry || null;
  const [picked, setPicked] = useState(null);
  const expiry = picked && picked !== nearest && expiries.includes(picked) ? picked : null;   // null: the nearest
  // T-3995 (live 17 Nov 2026: the page's top row named 9 indices, this row 7): every index of the one list, in its order;
  // one without recorded option data stays in the row, disabled and labelled, never dropped
  return (
    <section id="option-tables" className={`ui-card ${s.tablesSection}`} data-full-width="" data-testid="option-tables-section" aria-label={`Option tables · ${indexName(symbol)}`}>
      <header className={`ui-card-head ${s.tablesHead}`} data-tables-head="">
        <h2 className="ui-card-title">Option tables · {indexName(symbol)}</h2>
        <IndexPicks symbol={symbol} indices={indices} />
        <div role="group" aria-label="Expiry" className={s.tablesPicks}>
          {expiries.length
            ? expiries.map((x, i) => (
              <button key={x} type="button" className="ui-btn" data-expiry={x} aria-pressed={(expiry || nearest) === x}
                data-pressed={(expiry || nearest) === x ? 'yes' : undefined} onClick={() => setPicked(x)}>
                {shortDate(x)}{i === 0 ? ' (nearest)' : ''}
              </button>))
            : <span className="ui-state">Expiry {nearest ? `${shortDate(nearest)} (nearest)` : 'not read yet'}</span>}
        </div>
        <span className="ui-state">Reference only. Kite-derived.</span>
      </header>
      <div className={s.rowStack}>
      {BIG_TABLES.map(tb => (
        <div key={tb.id} className={`ui-card-body ${s.tablesPart}`} data-big-table={tb.id}>
          <h3 className="ui-card-title">{tb.title}</h3>
          <p className="ui-state" title={`from ${tb.from}`}>{tb.desc}{tb.id !== 'chain' && expiry ? ' Nearest expiry.' : ''}</p>
          {/* T-4193: this table's own reads poll only while it is on screen */}
          <OnScreenPolling className={s.tablesBody}>{tb.id === 'chain' && expiry ? <ExpiryChain ctx={ctx} expiry={expiry} /> : bigTableBody(tb.id, { ...ctx, nearest })}</OnScreenPolling>
        </div>
      ))}
      </div>
    </section>
  );
}

/**
 * T-3681 (owner 16 Nov 2026: the charts were stacked, 3300 px of page): ONE chart area, a full-width row after every
 * card (layout.json grid.fullRow), with a picker. The viewer shows one chart or several, each the full width, one under
 * the other (T-4052: no half left empty). Only the picked charts are drawn (and read).
 */
export function chartRows(ctx, chartRequest, picked = DEFAULT_CHARTS, onToggle = null) {
  const shown = CHARTS.filter(c => (picked || DEFAULT_CHARTS).includes(c.id));
  const picker = (
    <div role="group" aria-label="Charts" className={s.tablesPicks} data-chart-picker="">
      {CHARTS.map(c => (
        <button key={c.id} type="button" className="ui-btn" data-chart-pick={c.id} aria-pressed={shown.some(x => x.id === c.id)}
          title={DRAWERS[c.id].title} onClick={() => onToggle && onToggle(c.id)}>{DRAWERS[c.id].short}</button>
      ))}
    </div>
  );
  return [{ id: CHART_AREA, title: 'Option charts', urgency: 'info', help: CHARTS.map(c => `${DRAWERS[c.id].title}: ${DRAWERS[c.id].desc}`).join(' '),
    // UI WP-2 (spec OC13): the source in plain words, never the names of the original's tabs
    chip: <span className="ui-state" data-testid="charts-source" title={CHARTS.map(c => `from ${DRAWERS[c.id].from}`).join(' · ')}>{chartsSource(ctx.session)}</span>,
    body: (
      <div className={s.chartArea}>
        {picker}
        <OnScreenPolling className={s.rowStack}>
          {shown.map(c => <div key={c.id} data-chart-row={c.id} className={s.tablesPart}>
            {shown.length > 1 ? <h3 className="ui-card-title">{DRAWERS[c.id].short}</h3> : null}{drawerBody(c.id, ctx, chartRequest)}</div>)}
        </OnScreenPolling>
      </div>) }];
}

/** T-4052 (owner 17 Nov 2026: 'Price vs OI for a strike, Strike buildup lab - should be shown in the page always open
 *  not in model'): the two tools as full-width cards after the chart area (layout.json grid.fullRow), always open, never
 *  a popup; each draws for the page's index. */
export function toolRows(ctx) {
  return Object.entries(TOOL_ROWS).map(([id, card]) => ({ id: card, title: DRAWERS[id].title, urgency: 'info', help: DRAWERS[id].desc,
    body: <OnScreenPolling data-tool-row={id}>{drawerBody(id, ctx, null)}</OnScreenPolling> }));
}

/** T-4052: the one line over the cards naming the index they show and its time; while a newly picked index loads it says
 *  the cards still show the last one (lib/held-choice.ts), so nothing is hidden and nothing is drawn under the wrong name. */
export function shownWords(symbol, updating = null, oi = null) {
  const at = istClock(snapshotStamp(oi));
  const asOf = at ? ` as of ${at} IST` : '';
  return updating ? `Loading ${indexName(updating)}… the cards still show ${indexName(symbol)}${asOf}.` : `${indexName(symbol)} options${asOf}.`;
}
function ShownLine({ symbol, updating, oi }) {
  return <p className="ui-state" data-testid="shown-index" data-updating={updating ? '' : undefined} role="status">{shownWords(symbol, updating, oi)}</p>;
}

/** UI WP-2 (spec OC13): where the charts' numbers come from, in plain words; off-market they are the close's. */
export const chartsSource = session => (session?.is_market_open ? 'Source: Kite · reference only' : 'Source: Kite, last values at the close · reference only');

/** Drawer contents (and the chart rows' bodies); called only while drawn. */
export function drawerBody(id, ctx, chartRequest) {
  const { symbol, symbols, session, now, data, renderers, actions, strike } = ctx;
  const request = chartRequest || (strike ? { symbol, strike: strike.strike, optionType: strike.type, at: 0 } : { symbol, strike: null, optionType: 'CE', at: 0 });
  if (id === 'oi') return <OiSymbolBlock symbol={symbol} {...(data.oi || {})} session={session} now={now} />;
  if (id === 'lab') return renderers.lab({ symbols, session, now });
  if (id === 'smartOi') return renderers.smartOi({ symbol, session, now });
  if (id === 'pvo') return renderers.pvo({ symbol, session, now, pvo: ctx.pvoLink || null });
  if (id === 'optionChart') {
    return renderers.optionChart({ request, atm: data.atm, session, now, onOpenChart: actions.openChart });
  }
  if (id === 'rules') { const V = QUESTION_VIEWS.ref; return <div className={s.cardQ} data-question="ref"><V ctx={ctx} /></div>; }
  return null;
}
