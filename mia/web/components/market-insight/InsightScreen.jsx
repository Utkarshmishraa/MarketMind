'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import PageHeader from '@/components/ui/PageHeader';
import s from './InsightScreen.module.css';
import ContextBand from './ContextBand';
import { OiTable, QUESTION_VIEWS } from './Questions';
import OiLadder from './OiLadder';
import { ChartDrawer, GlossaryCard, Info, Pill, Seg, Term, TourBanner } from './parts';
import { TOUR } from './teach';
import { DRAWERS, QUESTIONS, requestPlan, shortDate } from './model';
import { insightScreenModel } from './screen-model';
import InsightHeader from './InsightHeader';
import AtmSignalsTable from './AtmSignalsTable';
import { OiSymbolBlock } from './OiAnalyticsTab';
import StrikeLabTab from './StrikeLabTab';
import SmartOiTab from './SmartOiTab';
import PriceVsOiTab from './PriceVsOiTab';
import OptionChartTab from './OptionChartTab';
import IndexChartTab from './IndexChartTab';
import OptionConfluenceTab from './OptionConfluenceTab';
import { ChainView } from './OptionChainTab';
import { useMarketInsight } from '@/hooks/useMarketInsight';
import { StaleAfterContext } from './ui';
import { DECISION_SUPPORT, PAIRS, PROVIDER_NOTE, pairOf } from './lib/labels';
import { useTestMode } from '@/hooks/useTestMode';
import {createLearnPreference} from '@/components/ui/learn-preference';
import ScannerHome from './ScannerHome';

// Market insight: context band first, then five questions and a Reference corner, charts on demand, one shared stale
// limit from config, and the teaching layer. This is the single supported Insight screen; legacy links resolve here.
// Read-only: every request is a GET through this app's relays; nothing here writes, sizes, approves or orders.
// T-1227: container = hooks/useMarketInsight (React Query) -> screen-model.js (mapper) -> InsightScreenView.

/** Self-fetching panels: created only when their drawer / question is open. Tests inject fixture-bound views. */
export const DEFAULT_RENDERERS = {
  lab: ({ symbols, session, now }) => <StrikeLabTab key={symbols.join('|')} symbols={symbols} session={session} now={now} />,
  smartOi: ({ symbol, session, now }) => <SmartOiTab initialSymbol={symbol} session={session} now={now} />,
  pvo: ({ symbol, session, now, pvo }) => <PriceVsOiTab key={symbol} initialSymbol={symbol} session={session} now={now} link={pvo && pvo.symbol === symbol ? pvo : null} />,
  optionChart: ({ request, atm, session, now, onOpenChart }) => <OptionChartTab request={request} atm={atm} session={session} now={now} onOpenChart={onOpenChart} />,
  indexChart: ({ symbol, session, now }) => <IndexChartTab initialSymbol={symbol} session={session} now={now} />,
  confluence: ({ symbol, session, now, onOpenChart, compact = false }) => <OptionConfluenceTab key={symbol} initialSymbol={symbol} session={session} now={now} onOpenChart={onOpenChart} compact={compact} />,
  // T-1281: the scanner + Dashboard movers card reads its own data (React Query), so it is a renderer like the drawers and
  // the pure InsightScreenView stays renderable from fixtures without a query client.
  scanner: () => <ScannerHome />,
};

const LEARN_KEY = 'marketmind.mi.v2.learn';
const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY, {enabledValue: '1', disabledValue: '0'});

export default function InsightScreen({ initial = {}, renderers = DEFAULT_RENDERERS, layoutToggle = null }) {
  const [symbol, setSymbol] = useState(initial.index || 'NIFTY');
  const [q, setQ] = useState(initial.q || (initial.strike ? 'q3' : 'q1'));
  const [strike, setStrike] = useState(initial.strike || null);
  const [drawer, setDrawer] = useState(initial.pvo ? 'pvo' : null);   // T-1062: an alert link opens Price vs OI
  const [chartRequest, setChartRequest] = useState(null);
  const [ui, setUi] = useState({ bandWhy: '', aWhy: false, term: '', tour: 0, learn: false });
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
  useEffect(() => { if (readLearn()) setUi(u => ({ ...u, learn: true })); }, []);

  const pair = pairOf(symbol);
  const symbols = PAIRS[pair].symbols;
  const plan = requestPlan({ q, drawer });
  const on = k => plan.has(k);

  // T-1139 (no flicker: an empty refresh keeps the same key's last good rows) lives in the hook; chain and decision are
  // read only while a question or drawer needs them.
  const reads = useMarketInsight({ symbol, chainOn: on('market/option-chain'), decisionOn: on('signals/decision') });
  const { config, catalogue, session, indices, provider, oi, atm, smartMoney, chain, decision } = reads;

  const pickSymbol = useCallback(v => { setSymbol(v); setStrike(null); setChartRequest(null); setUi(u => ({ ...u, bandWhy: '' })); }, []);
  const actions = useMemo(() => ({
    setQ: id => { setQ(id); setUi(u => ({ ...u, aWhy: false })); },
    setSymbol: pickSymbol,
    setPair: p => pickSymbol(PAIRS[p].symbols[0]),
    setStrike: v => { setStrike(v); setChartRequest(null); },
    openDrawer: id => setDrawer(id),
    closeDrawer: () => setDrawer(null),
    openChart: (sym, k, type) => { setSymbol(sym); setStrike({ strike: k, type }); setQ('q3'); setChartRequest({ symbol: sym, strike: k, optionType: type, at: Date.now() }); setDrawer('optionChart'); },
    openTerm: id => setUi(u => ({ ...u, term: id })),
    closeTerm: () => setUi(u => ({ ...u, term: '' })),
    setBandWhy: id => setUi(u => ({ ...u, bandWhy: id })),
    toggleAWhy: () => setUi(u => ({ ...u, aWhy: !u.aWhy })),
    toggleLearn: () => setUi(u => { writeLearn(!u.learn); return { ...u, learn: !u.learn }; }),
    startTour: () => setUi(u => ({ ...u, tour: 1 })),
    tourNext: () => setUi(u => ({ ...u, tour: u.tour >= TOUR.length ? 0 : u.tour + 1 })),
    tourSkip: () => setUi(u => ({ ...u, tour: 0 })),
    refresh: () => [config, catalogue, session, indices, provider, oi, atm, smartMoney, chain, decision].forEach(x => x.reload()),
  }), [pickSymbol, config, catalogue, session, indices, provider, oi, atm, smartMoney, chain, decision]);

  // The ONE shared stale limit: market_context.yaml stale_after_seconds via the config route. null until it is read
  // (or when it cannot be read): ages are shown, nothing is called LIVE without the limit.
  const staleAfter = typeof config.data?.stale_after_seconds === 'number' ? config.data.stale_after_seconds : null;
  // A stable request for the option chart drawer (OptionChartTab re-applies its request whenever the object changes).
  const strikeKey = strike ? `${strike.strike}${strike.type}` : '';
  const { status: testStatus } = useTestMode();   // 8 Oct: demo-flagged data only outside market hours
  const optionRequest = useMemo(() => chartRequest
    || (strike ? { symbol, strike: strike.strike, optionType: strike.type, at: 0 } : { symbol, strike: null, optionType: 'CE', at: 0 }),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [chartRequest, symbol, strikeKey]);
  return (
    <StaleAfterContext.Provider value={staleAfter}>
      <InsightScreenView {...{ symbol, symbols, pair, q, strike, drawer, chartRequest: optionRequest, ui, now, actions, renderers, staleAfter, layoutToggle }} pvoLink={initial.pvo ? { ...initial.pvo, symbol: initial.index } : null}
        data={{ config, catalogue, session, indices, provider, oi, atm, smartMoney, chain, decision }} testStatus={testStatus} />
    </StaleAfterContext.Provider>
  );
}

/** Pure render of the page from the polled queries (the tests render this with fixtures). */
export function InsightScreenView({ symbol, symbols, pair, q, strike, drawer, chartRequest = null, ui, now, actions, renderers = DEFAULT_RENDERERS, data, staleAfter = null, testStatus = null, layoutToggle = null, pvoLink = null }) {
  const { sess, cfg, entry, lotSize, frozen, baselineText, useLastSessionOi, windowText, expiry, walls, source, demoView, optionDated } =
    insightScreenModel({ data, symbol, testStatus });
  const tourTarget = ui.tour ? TOUR[ui.tour - 1].target : null;
  const mainQuery = id => ({ q1: data.oi, q2: data.atm, q3: data.chain, q4: data.atm, q5: data.indices, ref: data.decision }[id]);
  const ctx = { symbol, symbols, pair, session: sess, now, staleAfter, config: cfg, data, entry, lotSize, walls, pvoLink,
    frozen, expiry, baselineText, useLastSessionOi, windowText, strike, learn: ui.learn, aWhy: ui.aWhy, tourTarget, actions, renderers, mainQuery };
  const View = QUESTION_VIEWS[q] || QUESTION_VIEWS.q1;
  const rootRef = useInfoDismiss();

  return (
    <main className={`${s.root} ${s.screen}`} data-layout="market-insight" data-testid="market-insight-screen" ref={rootRef}>
      <PageHeader title="Insight" />
      <div className={s.strip} data-tour="strip">
        <InsightHeader pair={pair} onPair={actions.setPair} session={sess} dataSource={source}
          onRefresh={actions.refresh} refreshing={data.indices?.loading} />
        <Seg label="Context index" value={symbol} onChange={actions.setSymbol} options={symbols.map(x => [x, x])} />
        <span className={`${s.provenance} ${tourTarget === 'desk' ? s.tourTarget : ''}`} data-tour="desk">
          <Term id="kite" onOpen={actions.openTerm}>Kite-derived</Term>
          <Info label="Kite-derived" align="right">{PROVIDER_NOTE} OI is reported by Kite in units and shown in lots too; every PCR names its strike window. The Orchestrator desk&apos;s Market context card reads the same Insight data with the same stale limit ({cfg?.stale_source || 'market_context.yaml'}). Context, never confirmation: nothing on this page is counted by a gate or an approval. {DECISION_SUPPORT}</Info>
        </span>
        {layoutToggle}
        <span className={s.grow} />
        {demoView.label ? <Pill tone="demo">{demoView.label}</Pill> : null}
        <button type="button" className={`${s.btn} ${s.controlLearn}`} aria-pressed={ui.learn} onClick={actions.toggleLearn}>Learn {ui.learn ? 'ON' : 'OFF'}</button>
        <button type="button" className={`${s.btn} ${s.controlTour}`} onClick={actions.startTour}>Tour</button>
      </div>
      <TourBanner step={ui.tour} onNext={actions.tourNext} onSkip={actions.tourSkip} />
      {/* T-895: one short line per banner; the detail sits behind its ⓘ */}
      {cfg === null && data.config && !data.config.loading ? <div className={s.banner} data-tone="warn"><strong>STALE LIMIT NOT LOADED</strong><span>ages shown, nothing called LIVE</span>
        <Info label="Stale limit not loaded">{data.config.error || 'The config route answered nothing'}: ages are shown, nothing is called LIVE.</Info></div> : null}
      {cfg?.problems?.length ? <div className={s.banner} data-tone="warn"><strong>CONFIG</strong><span>{cfg.problems.length} problem{cfg.problems.length === 1 ? '' : 's'}</span><Info label="Config problems">{cfg.problems.join('; ')}</Info></div> : null}
      {frozen.frozen ? (
        <div className={s.banner} data-tone="warn" role="status"><strong>SPOT FROZEN</strong>
          <span>{frozen.since ? `from ${frozen.since}` : 'closing auction'} · spot-based values UNAVAILABLE</span>
          <Info label="Spot frozen">{frozen.text} {symbol} FUT as a live proxy: UNAVAILABLE (not in the Insight feed).</Info></div>
      ) : null}
      {expiry.isExpiryDay ? (
        <div className={s.banner} data-tone="info" role="status"><strong>EXPIRY DAY</strong>
          <span>settles {cfg?.schedule?.expiry_instant || 'at the close'} · {expiry.next ? `next series ${expiry.next.label}` : 'next series not loaded'}</span>
          <Info label="Expiry day">IV and theta are unstable (under 1 day to the {cfg?.schedule?.expiry_instant || 'settlement'} instant). No automatic switch to the next series{expiry.next ? `; next series ${expiry.next.label}` : '; the next series is not in the loaded feed'}.</Info></div>
      ) : null}
      {optionDated ? <div className={s.banner} data-tone="info"><strong>DATED</strong><span>option data from {shortDate(optionDated)}, not today</span></div> : null}

      {!demoView.show ? <div className={s.banner} data-tone="warn" role="status" data-testid="no-live-data"><strong>NO LIVE DATA</strong><span className={s.grow}>{demoView.empty}</span></div> : <>
      <ContextBand ctx={ctx} open={ui.bandWhy} onWhy={actions.setBandWhy} onTerm={actions.openTerm} tour={tourTarget === 'band'} />

      {/* T-1145 RECURRING root cause (owner 20 Oct: clicking indices one by one, "the section expands and shrinks again"): with
          no strikes (loading a new index, or an index without OI) the ladder used to collapse and the panel took the full
          width, so every card re-flowed (CLS 0.55 live). The two columns are fixed; the ladder says why it is empty inside its column. */}
      <div className={s.main} data-testid="mi-content-row">
        <OiLadder ctx={ctx} />
        <div className={s.questionPanel} data-testid="mi-panel">
          {/* T-608: every question is a visible tab (a wrapping grid, never a sideways rail); arrow keys, Home and End move between them */}
          <div role="tablist" aria-label="Questions" className={`${s.rail} ${tourTarget === 'questions' ? s.tourTarget : ''}`} data-tour="questions" onKeyDown={e => onTabKey(e, actions.setQ)}>
            {QUESTIONS.map(x => (
              <button key={x.id} type="button" role="tab" id={`mi-tab-${x.id}`} aria-controls="mi-question-view" aria-selected={q === x.id} tabIndex={q === x.id ? 0 : -1}
                className={s.qBtn} onClick={() => actions.setQ(x.id)} data-q={x.id} aria-label={x.short === x.title ? x.title : `${x.short}: ${x.title}`} title={`${x.title} · ${x.sub}`}>
                <span className={s.qTitle}>{x.short}</span>
              </button>
            ))}
          </div>
          <section className={s.view} id="mi-question-view" role="tabpanel" aria-labelledby={`mi-tab-${q}`} aria-live="polite" data-question={q}>
            <View ctx={ctx} />
          </section>
        </div>
      </div>

      {Object.keys(DRAWERS).map(id => (
        <ChartDrawer key={id} id={id} open={drawer === id} onClose={actions.closeDrawer}>
          {() => drawerBody(id, ctx, chartRequest)}
        </ChartDrawer>
      ))}
      </>}
      {renderers.scanner ? renderers.scanner() : null}
      {ui.term ? <GlossaryCard id={ui.term} onClose={actions.closeTerm} /> : null}
    </main>
  );
}

/** T-895: Esc or a click outside closes an open ⓘ explanation (native <details data-info>), so it never lingers. */
function useInfoDismiss() {
  const ref = useRef(null);
  useEffect(() => {
    const root = ref.current;
    if (!root) return undefined;
    const close = except => root.querySelectorAll('details[data-info][open]').forEach(d => { if (d !== except) d.open = false; });
    const onKey = e => { if (e.key === 'Escape') close(null); };
    const onClick = e => close(e.target instanceof Element ? e.target.closest('details[data-info]') : null);
    document.addEventListener('keydown', onKey);
    document.addEventListener('click', onClick);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('click', onClick); };
  }, []);
  return ref;
}

/** T-608 tablist keys (WAI-ARIA tabs, automatic activation): Left/Up and Right/Down wrap, Home and End jump. */
export function onTabKey(e, select) {
  const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1, Home: 'first', End: 'last' };
  if (!(e.key in keys)) return;
  const tabs = [...e.currentTarget.querySelectorAll('[role="tab"]')];
  const at = tabs.indexOf(e.target);
  if (at < 0 || !tabs.length) return;
  const k = keys[e.key];
  const next = k === 'first' ? 0 : k === 'last' ? tabs.length - 1 : (at + k + tabs.length) % tabs.length;
  e.preventDefault();
  tabs[next].focus();
  select(tabs[next].getAttribute('data-q'));
}

/** Drawer contents; called only while that drawer is open. */
export function drawerBody(id, ctx, chartRequest) {
  const { symbol, symbols, session, now, data, renderers, actions, strike } = ctx;
  const request = chartRequest || (strike ? { symbol, strike: strike.strike, optionType: strike.type, at: 0 } : { symbol, strike: null, optionType: 'CE', at: 0 });
  if (id === 'oiTable') return <OiTable ctx={ctx} />;
  if (id === 'oi') return <OiSymbolBlock symbol={symbol} {...(data.oi || {})} session={session} now={now} />;
  if (id === 'matrix') return <AtmSignalsTable {...(data.atm || {})} session={session} now={now} onOpenChart={actions.openChart} initialSymbol={symbol} />;
  if (id === 'lab') return renderers.lab({ symbols, session, now });
  if (id === 'smartOi') return renderers.smartOi({ symbol, session, now });
  if (id === 'pvo') return renderers.pvo({ symbol, session, now, pvo: ctx.pvoLink || null });
  if (id === 'optionChart') {
    return renderers.optionChart({ request, atm: data.atm, session, now, onOpenChart: actions.openChart });
  }
  if (id === 'indexChart') return renderers.indexChart({ symbol, session, now });
  if (id === 'chain') return <ChainView symbols={symbols} active={symbol} setActive={actions.setSymbol} chain={data.chain || {}} atm={data.atm} session={session} now={now} compact />;
  if (id === 'confluence') return renderers.confluence({ symbol, session, now, onOpenChart: actions.openChart, compact: true });
  return null;
}
