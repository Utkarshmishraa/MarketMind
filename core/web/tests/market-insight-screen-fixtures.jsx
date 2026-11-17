import { StrikeLabView } from '../components/market-insight/StrikeLabTab.jsx';
import { SmartOiView } from '../components/market-insight/SmartOiTab.jsx';
import { PriceVsOiView } from '../components/market-insight/PriceVsOiTab.jsx';
import { OptionChartView } from '../components/market-insight/OptionChartTab.jsx';
import { ConfluenceView } from '../components/market-insight/OptionConfluenceTab.jsx';
import AtmSignalsTable from '../components/market-insight/AtmSignalsTable.jsx';
import { ChainView } from '../components/market-insight/OptionChainTab.jsx';
import * as F from './market-insight-fixtures.js';
import { TablesSection, chartRows, drawerBody, optionsScreen, toolRows } from '../components/market-insight/InsightScreen.jsx';
import { ChartDrawer, GlossaryCard } from '../components/market-insight/parts.jsx';

// T-392: SIMULATED data and fixture-bound renderers for the Market insight page (shared by the field checklist and
// the v2 tests). The page renders its self-fetching panels through `renderers`; these bind them to fixture views.
const noop = () => {};
const base = { session: F.OPEN, now: F.NOW };
const atm = F.q(F.ATM);
const labCols = [{ live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE) }, { live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE) }];

export const FIXTURE_RENDERERS = {
  lab: () => <StrikeLabView symbols={['NIFTY', 'BANKNIFTY']} mode="LIVE" setMode={noop} range={5} setRange={noop} filter="ALL" setFilter={noop}
    dates={['2026-10-07']} date="2026-10-07" setDate={noop} cols={labCols} idx={0} setIdx={noop} playing={false} setPlaying={noop} isOpen {...base} />,
  smartOi: () => <SmartOiView symbol="NIFTY" setSymbol={noop} interval={5} setInterval={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']}
    date="2026-10-07" setDate={noop} range="ALL" setRange={noop} data={F.SMART_OI} loading={false} reload={noop} {...base} />,
  pvo: () => <PriceVsOiView symbol="NIFTY" setSymbol={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']} date="2026-10-07" setDate={noop}
    interval={1} setInterval={noop} strike={null} setStrike={noop} data={F.PVO} loading={false} {...base} />,
  optionChart: () => <OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
    active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={atm} {...base} />,
  confluence: () => <ConfluenceView symbol="NIFTY" range={2} filter="ALL" data={F.CONFLUENCE} loading={false} setSymbol={noop} setRange={noop} setFilter={noop} {...base} />,
  // T-1655: the same components and props as the page's (InsightScreen DEFAULT_RENDERERS), imported at once for a static render
  matrix: ({ symbol, atm: a, session, now, onOpenChart, indices = null }) => <AtmSignalsTable {...(a || {})} session={session} now={now} onOpenChart={onOpenChart} symbol={symbol} indices={indices} />,
  chain: ({ symbol, symbols, setSymbol, chain, atm: a, session, now }) => <ChainView symbols={symbols} active={symbol} setActive={setSymbol} chain={chain || {}} atm={a} session={session} now={now} compact />,
};

export const SCREEN_DATA = {
  config: F.q(F.CONTEXT_CONFIG), session: F.q({ ...F.OPEN, current_date_ist: '2026-10-07' }), provider: F.q(F.PROVIDER),
  oi: F.q(F.OI), atm, smartMoney: F.q(F.SMART_MONEY), chain: F.q(F.CHAIN), decision: F.q(F.DECISION),
};

// T-1402: Options is the one-layout template now: the card grid draws in the browser (after mount), so a static render of
// the page shows its frame only. The content tests render what the page shows in one piece instead: every KPI (label,
// value, change, help), every card (title, chip, body, "more" and drawer detail) and the open chart drawer.
export function OptionsPrint(props) {
  const { ctx, kpis, cards } = optionsScreen({ ui: { bandWhy: '', aWhy: false, term: '', tour: 0, learn: false }, ...props });
  return <main data-testid="market-insight-screen">
    {kpis.map(k => <section key={k.id} data-kpi={k.id} title={[k.help, k.source].filter(Boolean).join(' · ')}>{k.label} {k.value ?? k.reason} {k.unit || ''} {k.change || ''}{k.detail || null}</section>)}
    {cards.map(c => <article key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.chip || null}{c.body}{c.full || null}{c.detail || null}{c.footer || null}</article>)}
    {/* T-3663: the two chart rows (full width, always shown) after the cards, as the page draws them */}
    {cards.length ? [...chartRows(ctx, props.chartRequest || null), ...toolRows(ctx)].map(c => <article key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.chip}{c.body}</article>) : null}
    {props.ui?.term ? <GlossaryCard id={props.ui.term} onClose={() => {}} /> : null}
    {cards.length ? <TablesSection ctx={ctx} /> : null}   {/* owner 16 Nov 2026: the big tables' fixed section after the cards */}
    {props.drawer ? <ChartDrawer id={props.drawer} open onClose={() => {}}>{() => drawerBody(props.drawer, ctx, props.chartRequest || null)}</ChartDrawer> : null}
  </main>;
}
