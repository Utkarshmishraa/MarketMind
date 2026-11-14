'use client';
// T-1475 (owner 23 Oct 21:20: "when we get a contract details we always have to jump to chart page to see the details"):
// the ONE Contract quick view. It opens in the shared right-side drawer (ui/Drawer, var(--drawer-w) = 45 % of the page
// area, left of the Alert box) from every page: the shell holds ONE ContractQuickViewProvider; Trades, Holdings, Options,
// the Alert box and News open it with <ContractLink> (a real button: Enter / Space open it) or useContractQuickView();
// the Desk (an iframe in the shell) posts {mm: 'desk-quick-view', v: 1, contract} and app/orchestrator/page.jsx opens the
// same drawer (no second drawer in the Desk). Esc or "Close · Esc" closes it and focus returns to what opened it.
// Content: today's 5-minute chart with MIA levels vs YOUR GTT / own stop labelled as on Charts, the last price with its
// source and (only when stale) its age, OI / IV / spread / liquidity when known, the linked idea or trade with its
// status, and "Open full chart". Data: hooks/useContractQuickView.js; rules: ./quick-view-model.js. Read-only.
// T-1655: this file (chart, reads) is downloaded only when a quick view opens; the provider, the hook, <ContractLink>
// and the drawer entry (the app's one drawer, ui/Drawer, T-1666) live in ./quick-view-context.jsx.
import {useMemo} from 'react';
import AskAbout from '@/components/ask/AskAbout';
import {useAgeNow} from '@/components/ui/use-now';
import {QUICK_VIEW_RANGE, QUICK_VIEW_TIMEFRAME, useContractQuickViewData} from '@/hooks/useContractQuickView';
import {useContractQuickView} from './quick-view-context';
import PairedChart from './PairedChart';
import {paneLevels, resolvePair} from './pairing';
import EmptyState from '@/components/ui/EmptyState';
import {InstrumentNews} from '@/components/ai/news/NewsIntel';
import styles from './ContractQuickView.module.css';

// the underlying pane of the quick view draws the market levels a trader reads first (previous day, opening range)
const QUICK_VIEW_GROUPS = Object.freeze({prev: true, orb: true});

const LINE_STYLE = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];
const LEVELS_EMPTY = Object.freeze({
  mia: {title: 'No rule levels', reason: 'Entry, stop and targets show here when an idea on this contract has them.'},
  yours: {title: 'No levels of yours', reason: 'Your stop and targets show here once you hold this contract and set them in Trades.'},
});

export function Levels({levels}) {
  const mia = levels.lines.filter(l => l.owner === 'mia'), yours = levels.lines.filter(l => l.owner === 'yours');
  // T-2547: an empty list says why and when it fills, never a bare "none"
  const list = (rows, who) => (rows.length
    ? <ul className={styles.levelList} data-testid={`quick-view-levels-${who}`}>
      {rows.map(l => <li key={l.id} data-owner={who}><i style={{borderTopColor: l.color, borderTopStyle: LINE_STYLE[l.lineStyle] || 'solid'}} aria-hidden="true" />{l.title}</li>)}
    </ul>
    : <div data-testid={`quick-view-levels-${who}`}><EmptyState {...LEVELS_EMPTY[who]} /></div>);
  return (
    <section className={styles.levels} aria-label="Levels" data-testid="quick-view-levels" data-count={levels.lines.length}>
      <div><h3>Rule levels</h3>{list(mia, 'mia')}</div>
      <div><h3>Your levels</h3>{list(yours, 'yours')}</div>
      {levels.notes.length && !levels.lines.length ? <p className={styles.dim}>{levels.notes[0]}</p> : null}
    </section>
  );
}

/** The drawer body; mounted only while open, so every read below starts with it and stops when it closes. */
export function ContractQuickView({contract}) {
  const now = useAgeNow();
  const {staleSeconds, closed} = useContractQuickView();
  const {view, candles, closedBars, position, idea, target, liveTime, chart} = useContractQuickViewData(contract, {nowMs: now ?? Date.now(), staleSeconds, closed});
  const levelSig = view.levels.lines.map(l => `${l.title}@${l.price}`).join('|');
  const lines = useMemo(() => view.levels.lines.map(l => ({id: l.id, group: l.group, price: l.price, title: l.title, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle})),
    [levelSig]); // eslint-disable-line react-hooks/exhaustive-deps
  // T-1510 (owner 23 Oct 22:05: "chart should always show underlying and option charts together"): an option or future
  // shows its underlying on top (the paired chart, compact); a stock or index stays one pane
  const pair = useMemo(() => resolvePair({symbol: target?.symbol || contract.symbol, exchange: target?.exchange || contract.exchange,
    kind: position?.kind || contract.kind, underlying: position?.underlying || contract.underlying, label: view.title}),
  [target?.symbol, target?.exchange, contract.symbol, contract.exchange, contract.kind, contract.underlying, position?.kind, position?.underlying, view.title]);
  const underSymbol = pair?.mode === 'pair' ? pair.underlying.symbol : null;
  const underLines = useMemo(() => (underSymbol ? paneLevels({role: 'underlying', symbol: underSymbol, trade: position, ideas: idea ? [idea] : [], recordId: contract.ideaId ?? null}).lines : []),
    [underSymbol, position, idea, contract.ideaId]);
  // A price line does not widen the price scale, so a stop below today's range was off the chart: two invisible series
  // at the lowest and highest level stretch the scale over every level (nothing is drawn for them).
  const t0 = candles[0]?.time, t1 = candles.at(-1)?.time;
  const prices = lines.map(l => l.price);
  const lo = prices.length ? Math.min(...prices) : null, hi = prices.length ? Math.max(...prices) : null;
  const reach = useMemo(() => (lo === null || !Number.isFinite(t0) || !Number.isFinite(t1) ? null
    : [lo, hi].map((p, i) => ({id: `reach${i}`, color: 'rgba(0, 0, 0, 0)', points: t0 === t1 ? [{time: t0, value: p}] : [{time: t0, value: p}, {time: t1, value: p}]}))),
  [lo, hi, t0, t1]);
  return (
    <div className={styles.root} data-testid="quick-view" data-symbol={view.symbol} data-candles={chart.count} data-levels={view.levels.lines.length}>
      <p className={styles.name} title={view.symbol}>{view.title}</p>
      <div className={styles.price} data-testid="quick-view-ltp" data-state={view.ltp.state} title={view.ltp.exact || undefined}>
        <b className={styles.ltp}>{view.ltp.text}</b>
        <span className={styles.source} data-testid="quick-view-ltp-source" title={view.ltp.title}>{view.ltp.source}</span>
        {/* T-2864: when the price was true, always (a price from an earlier session says its day) */}
        {view.ltp.at ? <span className={styles.source} data-testid="quick-view-ltp-at">{`at ${view.ltp.at}`}</span> : null}
        {view.ltp.chip ? <span className="ui-age" data-state={view.ltp.state} data-testid="quick-view-ltp-age">{view.ltp.chip}</span> : null}
      </div>
      <div className={styles.chart} data-testid="quick-view-chart" data-state={chart.loading ? 'loading' : chart.error ? 'error' : candles.length ? 'ok' : 'empty'}>
        {pair ? <PairedChart pair={pair} range={QUICK_VIEW_RANGE} timeframe={QUICK_VIEW_TIMEFRAME} compact paneHeight={pair.mode === 'pair' ? 190 : 280}
          nowMs={now ?? Date.now()} staleSeconds={staleSeconds} marketClosed={closed} levels={{underlying: underLines}}
          groupsOn={QUICK_VIEW_GROUPS} words={pair.mode === 'pair' ? {} : undefined}
          panes={{[pair.mode === 'pair' ? 'contract' : 'single']: {key: `qv:${contract.key}`, closed: closedBars, candles, lines, overlays: reach, liveTime,
            title: pair.mode === 'pair' ? view.title : '', label: `${view.title}: ${(view.session || 'today').toLowerCase() === 'today' ? 'today' : view.session}, 5-minute candles`,
            emptyText: chart.loading ? 'Loading today’s 5-minute candles…' : '',
            // T-2564: the failed candle read, with a Retry of this read only (the raw error under Details)
            error: chart.error ? {what: 'today’s 5-minute candles', lastGood: chart.at, onRetry: chart.retry, detail: chart.error} : null,
            empty: chart.loading || chart.error ? null : {title: 'No candles today yet', reason: 'A 5-minute candle shows once this contract trades.', today: true}}}} /> : null}
        <p className={styles.dim} data-testid="quick-view-session">{view.session || 'Today'} · 5-minute candles{chart.count ? ` · ${chart.count} closed` : ''}</p>
      </div>
      {contract.note ? <p className={styles.dim} data-testid="quick-view-note">{contract.note}</p> : null}
      {/* T-2458: ask about this contract's company or index (an option or future: its underlying) */}
      <p className={styles.dim}><AskAbout symbol={contract.underlying || contract.symbol} /></p>
      <Levels levels={view.levels} />
      {/* T-3611 step 8: this instrument's news, events, exposure links and graded event studies */}
      <InstrumentNews symbol={contract.underlying || contract.symbol} />
      {view.facts.length ? (
        <dl className={styles.facts} data-testid="quick-view-facts">
          {view.facts.map(f => <div key={f.id} data-fact={f.id}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}
        </dl>
      ) : null}
      {view.links.length ? (
        <ul className={styles.links} data-testid="quick-view-links">
          {view.links.map(l => <li key={l.id} data-link={l.id} data-status={l.status}><b>{l.kind}</b> <span className="ui-chip" data-tone="info">{l.status}</span> {l.text}</li>)}
        </ul>
      ) : null}
      <p className={styles.actions}>
        <a className="ui-btn" href={view.chartHref} data-testid="quick-view-full-chart">Open full chart</a>
      </p>
    </div>
  );
}

