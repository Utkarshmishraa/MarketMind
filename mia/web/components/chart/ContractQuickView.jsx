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
import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState} from 'react';
import Drawer from '@/components/ui/Drawer';
import {useAgeNow} from '@/components/ui/use-now';
import {QUICK_VIEW_RANGE, QUICK_VIEW_TIMEFRAME, useContractQuickViewData} from '@/hooks/useContractQuickView';
import {quickContract} from './quick-view-model';
import PairedChart from './PairedChart';
import {paneLevels, resolvePair} from './pairing';
import styles from './ContractQuickView.module.css';

// the underlying pane of the quick view draws the market levels a trader reads first (previous day, opening range)
const QUICK_VIEW_GROUPS = Object.freeze({prev: true, orb: true});

export const QUICK_VIEW_DRAWER_ID = 'quick-view';
const QuickViewContext = createContext({open: () => false, close: () => {}, current: null});
export const useContractQuickView = () => useContext(QuickViewContext);

/** The one quick view of the app. `staleSeconds` / `closed`: the shell's quote stale limit and market phase. */
export function ContractQuickViewProvider({children, staleSeconds = null, closed = false}) {
  const [current, setCurrent] = useState(null);   // {contract, onClosed}
  const ref = useRef(null);
  ref.current = current;
  const open = useCallback((input, {onClosed = null} = {}) => {
    const contract = quickContract(input);
    if (!contract) return false;
    setCurrent({contract, onClosed});
    return true;
  }, []);
  const close = useCallback(() => {
    const was = ref.current;
    setCurrent(null);
    if (was?.onClosed) { try { was.onClosed(); } catch { /* the drawer is closed either way */ } }
  }, []);
  const api = useMemo(() => ({open, close, current, staleSeconds, closed}), [open, close, current, staleSeconds, closed]);
  return <QuickViewContext.Provider value={api}>{children}</QuickViewContext.Provider>;
}

/**
 * Where the drawer is drawn: inside the shell's page area (positioned), so it covers the page from the right and never
 * the Alert box. Only mounted while open, so a page's own closed drawer stays the only `.ui-drawer` otherwise.
 */
export function ContractQuickViewDrawer() {
  const {current, close} = useContractQuickView();
  // The quick view is on top of any page drawer or Options chart overlay, so its keys are read first (capture) and stop
  // there: Esc closes only the quick view (the page drawer under it stays open), Tab cycles inside it (an overlay's own
  // focus trap underneath would otherwise pull focus back to itself).
  useEffect(() => {
    if (!current) return undefined;
    const onKey = (event) => {
      if (event.key === 'Escape') { event.stopPropagation(); event.preventDefault(); close(); return; }
      if (event.key !== 'Tab') return;
      const box = document.querySelector(`.ui-drawer[data-drawer="${QUICK_VIEW_DRAWER_ID}"]`);
      if (!box) return;
      event.stopPropagation();
      const items = [...box.querySelectorAll('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])')].filter(n => n.getClientRects().length);
      if (!items.length) { event.preventDefault(); return; }
      const first = items[0], last = items[items.length - 1], at = document.activeElement;
      if (!box.contains(at)) { event.preventDefault(); first.focus(); }
      else if (event.shiftKey && at === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && at === last) { event.preventDefault(); first.focus(); }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [current, close]);
  if (!current) return null;
  const c = current.contract;
  return <Drawer onClose={close} content={{id: QUICK_VIEW_DRAWER_ID, title: <span data-testid="quick-view-title">{c.label}</span>,
    state: c.exchange ? <span className="ui-chip" data-tone="info">{c.exchange}</span> : null,
    body: <ContractQuickView key={c.key} contract={c} />}} />;
}

/**
 * A contract or symbol that opens the quick view: a real <button> (Enter / Space open it, focus comes back to it on
 * close). `contract`: anything quickContract reads (a Tracker leg, a chain row's contract, {symbol, exchange}).
 * @param {{contract: object | null | undefined, children?: import('react').ReactNode, className?: string, title?: string,
 *   stopPropagation?: boolean, [attr: string]: unknown}} props
 */
export function ContractLink({contract, children, className = '', title, stopPropagation = false, ...rest}) {
  const {open} = useContractQuickView();
  const usable = Boolean(quickContract(contract));
  if (!usable) return <span className={className}>{children}</span>;
  // a caller's own class (a chip) styles the button; otherwise it reads as underlined text in its place
  return <button type="button" className={className ? `${className} ${styles.cursor}` : `${styles.link} ui-plain`} data-quick-view="open"
    title={title || 'Contract quick view: chart, price, levels (Esc closes)'} {...rest}
    onClick={(event) => { if (stopPropagation) event.stopPropagation(); open(contract); }}>{children}</button>;
}

const LINE_STYLE = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];

function Levels({levels}) {
  const mia = levels.lines.filter(l => l.owner === 'mia'), yours = levels.lines.filter(l => l.owner === 'yours');
  const list = (rows, who) => (
    <ul className={styles.levelList} data-testid={`quick-view-levels-${who}`}>
      {rows.map(l => <li key={l.id} data-owner={who}><i style={{borderTopColor: l.color, borderTopStyle: LINE_STYLE[l.lineStyle] || 'solid'}} aria-hidden="true" />{l.title}</li>)}
      {!rows.length ? <li className={styles.dim}>none</li> : null}
    </ul>
  );
  return (
    <section className={styles.levels} aria-label="Levels" data-testid="quick-view-levels" data-count={levels.lines.length}>
      <div><h3>MIA levels</h3>{list(mia, 'mia')}</div>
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
  const underLines = useMemo(() => (underSymbol ? paneLevels({role: 'underlying', symbol: underSymbol, trade: position, ideas: idea ? [idea] : []}).lines : []),
    [underSymbol, position, idea]);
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
        <span className={styles.source} data-testid="quick-view-ltp-source">{view.ltp.source}</span>
        {view.ltp.chip ? <span className="ui-age" data-state={view.ltp.state} data-testid="quick-view-ltp-age">{view.ltp.chip}</span> : null}
      </div>
      <div className={styles.chart} data-testid="quick-view-chart" data-state={chart.loading ? 'loading' : chart.error ? 'error' : candles.length ? 'ok' : 'empty'}>
        {pair ? <PairedChart pair={pair} range={QUICK_VIEW_RANGE} timeframe={QUICK_VIEW_TIMEFRAME} compact paneHeight={pair.mode === 'pair' ? 190 : 280}
          nowMs={now ?? Date.now()} staleSeconds={staleSeconds} marketClosed={closed} levels={{underlying: underLines}}
          groupsOn={QUICK_VIEW_GROUPS} words={pair.mode === 'pair' ? {} : undefined}
          panes={{[pair.mode === 'pair' ? 'contract' : 'single']: {key: `qv:${contract.key}`, closed: closedBars, candles, lines, overlays: reach, liveTime,
            title: pair.mode === 'pair' ? view.title : '', label: `${view.title}: today, 5-minute candles`,
            emptyText: chart.loading ? 'Loading today’s 5-minute candles…' : chart.error ? `Chart unavailable: ${chart.error}` : 'No candles today yet.'}}} /> : null}
        <p className={styles.dim}>Today · 5-minute candles{chart.count ? ` · ${chart.count} closed` : ''}</p>
      </div>
      <Levels levels={view.levels} />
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

export default ContractQuickView;
