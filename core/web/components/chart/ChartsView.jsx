// The Charts page, presentational (no effects, no network), so the server renderer and the tests draw every state: the
// key figures, the bar above the charts, the left menu, the paired chart (an option or future with its underlying on
// top; a stock or index alone), the line under it, and the side cards. The chart canvas comes in as `chartSlot`.
import {useState} from 'react';
import {DrawerProvider, KpiStrip, Loading} from '@/components/ui';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {candleSession} from '@/lib/market-day';
import {hmText} from '@/lib/market-calendar';
import {chartKpis} from './chart-kpis';
import PairedChart from './PairedChart';
import {inFreeze, lastCandleText, timeframeLabel} from './model';
import {freezeFooter, whyTexts} from '@/lib/chart-teaching';
import {SHOW_DEFAULT} from './display';
import {learnNotes, toolbarButtons, trendReasonFor} from './toolbar-model';
import {CandleTable, Help, HighLowCard, IdeasCard, LevelsCard, TradeCard} from './ChartCards';
import ChartMoodCard from '@/components/mood/ChartMoodCard';   // T-3747: the open symbol's market mood (information only)
import {ChartRail} from './ChartRail';
import {PickBar, Toolbar} from './ChartToolbar';
import styles from './LiveChart.module.css';

const PANE_IDS = ['rsi14', 'atr14', 'adx14'];
const EMPTY_KINDS = new Set(['none', 'weekend', 'holiday', 'early', 'unverified']);
const KEYS_HINT = 'Ctrl + wheel or a click then wheel zooms · drag back for older candles · arrows step one candle · Esc releases';

function Stage({d, p, view, show, shownLines, session}) {
  const panes = PANE_IDS.filter(id => p.indOn[id] && d.rules.other.ok).length;
  const single = {mode: 'single', single: {symbol: view.chartSymbol, exchange: view.exchange || null, label: view.title, index: Boolean(d.indexSeries)}};
  return (
    <div className={styles.stage} data-testid="live-chart-stage">
      {session ? <span className={styles.candleAge} data-testid="live-chart-candle-age" title="When the newest closed candle ended">
        {lastCandleText(session.lastTime, p.timeframe, Number.isFinite(p.nowMs) ? p.nowMs / 1000 : null,
          {today: d.phase?.date || null, waiting: d.age?.tone !== 'CLOSED', schedule: d.schedule, freezeKind: view.freezeKind})}</span> : null}
      {d.behind && !d.empty ? <p className={`${styles.banner} ${styles.slim} ${styles.emptyOverlay}`} data-kind="frozen" role="alert" data-testid="live-chart-behind"
        title={p.behind?.detail || undefined}>Today&apos;s candles not read: {p.behind?.reason || 'only earlier sessions came back'}. Showing up to {d.behind}.</p> : null}
      {d.empty ? <div className={`${styles.banner} ${styles.slim} ${styles.emptyOverlay}`} data-kind={d.empty.kind} data-testid="live-chart-empty" role={d.empty.kind === 'kite' ? 'alert' : d.empty.kind === 'error' ? undefined : 'status'}>
        {d.empty.kind === 'error' ? <ErrorState what="this chart's candles" message={d.empty.message} lastGood={null} onRetry={p.onRefresh} detail={d.empty.detail} />
          : EMPTY_KINDS.has(d.empty.kind) ? <EmptyState title={d.empty.text} /> : d.empty.text}{d.empty.reconnect ? <> <a href="/system">Open System</a></> : null}
      </div> : null}
      <div className={`${styles.frame} ${p.pair ? styles.pairedFrame : ''}`} data-panes={panes} data-focused-level={p.focusedLevel || undefined} data-live-candle={p.liveCandleTime || undefined}
        data-live-ohlc={p.liveOhlc} data-trend={p.trendState || undefined} data-session-divider={p.sessionDividerDate || undefined}
        data-ema20-points={d.indicators.ema20?.filter(v => v !== null).length || 0} data-testid="live-chart-frame">
        {p.decided === false ? <p className="ui-state" role="status" data-testid="live-chart-opening">Opening the chart…</p>
          : <PairedChart pair={p.pair || single} range={p.range} timeframe={p.timeframe} historyStart={p.historyStart} times={d.times} nowMs={p.nowMs}
            staleSeconds={p.staleSeconds} marketClosed={p.marketClosed} indOn={p.indOn} groupsOn={p.groupsOn} show={show} timeSync={p.timeSync}
            levels={p.peerLevels || {}} words={p.pair ? {contract: p.pair.source === 'idea' ? 'suggested option' : p.pair.source === 'trade' ? 'your trade' : undefined} : {}}
            panes={{[p.pair ? p.pair.main : 'single']: {node: p.chartSlot, closed: d.closed, lines: shownLines, liveTime: p.liveCandleTime,
              title: p.pair ? (p.pair.main === 'contract' ? view.title : undefined) : view.title, onAligned: p.onAligned},
            ...(p.pair && p.underlyingHistory ? {underlying: {history: p.underlyingHistory}} : {})}} />}
      </div>
    </div>
  );
}

function Below({d, p, view, why, notes}) {
  const z = d.zones.at(-1);
  return (
    <div className={styles.below} data-testid="live-chart-below">
      <div className={styles.readoutRow}>
        <p className={styles.readout} aria-live="polite" data-testid="live-chart-readout" title={KEYS_HINT}>{p.readout || '\u00a0'}</p>{/* UI WP-2 (spec CH9): the keys hint lives in Help, not on the face */}
        <p className={styles.legend} data-testid="live-chart-legend"><span className={styles.num} title={view.chartSymbol}>{view.title || view.chartSymbol} · {timeframeLabel(p.timeframe)} · {d.legend}</span>
          {' '}<Help label="forming candle" text={why.forming} />{d.weekly ? <> <Help label="week candles" text={why.weekly} /></> : null}</p>
        <button type="button" className={`${styles.btn} ${styles.inlineBtn}`} aria-expanded={p.showTable} onClick={p.onToggleTable}>Last 20 candles</button>
        {p.chainLink ? <a href={p.chainLink.href} data-testid="live-chart-chain-link">{p.chainLink.label}</a> : null}
        <details className={styles.about} data-testid="live-chart-about">
          <summary>Help</summary>
          <p className={styles.learn} data-testid="live-chart-keys">Click the chart, then ← → steps one candle. {KEYS_HINT}.</p>
          {notes.length ? <div data-testid="live-chart-learn">{notes.map(n => <p key={n.key} className={styles.learn} role="note" data-learn={n.key}><b>{n.label}</b> {n.text}</p>)}</div> : null}
          <p className={styles.disclaimer} data-testid="live-chart-disclaimer">Research only; not a buy or sell signal. Kite candles; lines use closed candles.</p>
        </details>
      </div>
      {p.groupsOn?.trend !== false && d.trend?.reason ? <p className={styles.reason} data-testid="live-chart-trend-note">Trend lines: {d.trend.reason}</p> : null}
      {d.underlyingNote ? <div className={styles.banner} data-kind="frozen" role="status">{d.underlyingNote} <Help label="frozen" text={why.frozen} /></div> : null}
      {p.note ? <div className={styles.banner} data-kind="info" role="status">{p.note}</div> : null}
      {p.oi?.note ? <div className={styles.banner} data-kind={p.oi.stale ? 'frozen' : 'info'} role="status" data-testid="live-chart-oi-note"
        data-oi-state={p.oi.state} data-oi-stale={p.oi.stale ? 'true' : undefined} data-oi-closed={p.oi.closed ? 'true' : undefined}>{p.oi.note}</div> : null}
      {d.closedNote ? <div className={styles.banner} data-kind="info" role="status">{d.closedNote}</div> : null}
      {z ? <p className={styles.freeze} data-testid="live-chart-freeze"><span className={styles.hatch} aria-hidden="true" />
        {freezeFooter(z, d.closed.filter(c => inFreeze(c, [z])).length)}{' '}<Help label="closing auction" text={why.frozen} /></p> : null}
      {p.showTable ? <CandleTable closed={d.closed} timeframe={p.timeframe} indexSeries={d.indexSeries} /> : null}
    </div>
  );
}

/** UI WP-2 (spec CH2): the side cards are loading only while the candle read itself is pending (never the paint). */
export const contextWaits = d => d?.empty?.kind === 'loading';

/** Props: d (deriveChart + chartNow), view, sections, selectedKey, range, timeframe, pair, peerLevels, underlyingHistory,
 *  indOn, groupsOn, show, oiOn, oi, loading, painted, note, readout, showTable, symbolIdeas, ideasProblem, journalProblem,
 *  fills, chartSlot and the handlers. */
export function ChartsView(p) {
  const {d, view} = p;
  const [sideOpen, setSideOpen] = useState(false);
  const why = whyTexts({freezeStart: hmText(d.times?.indexFrozen?.[0] ?? d.times?.auction?.[0]), freezeEnd: hmText(d.times?.indexFrozen?.[1] ?? d.times?.auction?.[1]), foClose: hmText(d.times?.foCont?.[1]),
    auctionStart: hmText(d.times?.auction?.[0]), auctionEnd: hmText(d.times?.auction?.[1])});
  const show = p.show || SHOW_DEFAULT;
  const shownLines = p.shownLines || d.lines;
  const firstLoad = d.empty?.kind === 'loading' || (d.closed.length > 0 && p.painted === false);
  // UI WP-2 (spec CH2, owner review 16 Nov: "Loading levels / high-low / ideas" stood all evening): the side cards wait
  // only for the read, never for the canvas paint (a page in a background tab is never painted); with candles in hand
  // they show the last good values, labelled closed off-market
  const contextLoading = contextWaits(d);
  const kpis = chartKpis({d, view, staleSeconds: p.staleSeconds, loading: p.loading || d.empty?.kind === 'loading', lines: p.shownLines || d.lines, indexFeed: p.indexFeed});
  const buttons = toolbarButtons({indOn: p.indOn, groupsOn: p.groupsOn, show, oiOn: p.oiOn || {}}, {rules: d.rules, indexSeries: d.indexSeries, oiSymbol: p.oiSymbol ?? null,
    trendReason: trendReasonFor(view, p.pair)});
  const session = candleSession(d.closed, {indexSeries: d.indexSeries});
  return (
    <main className={`ui-page ${styles.page}`} data-ui-page="Charts" data-kpis="yes">
      <DrawerProvider>
        <h1 className="ui-sr">Charts</h1>
        <KpiStrip kpis={kpis} label="Charts: key figures" />
        <div className={styles.root} data-testid="chart" data-first-load={firstLoad ? (p.pair ? p.pair.main : 'single') : undefined}>
          <Toolbar pick={<PickBar indices={p.indices} selectedKey={p.selectedKey} onSelect={p.onSelect} stockValue={p.stockValue} onStockChange={p.onStockChange}
            onStockSubmit={p.onStockSubmit} onStockClear={p.onStockClear} stockRef={p.stockRef} stockChoices={p.stockChoices} stockListLoading={p.stockListLoading}
            stockListError={p.stockListError} onStockPick={p.onStockPick} />} d={d} liveStatus={p.liveStatus} range={p.range} onRange={p.onRange} timeframe={p.timeframe}
            onTimeframe={p.onTimeframe} switchNote={p.switchNote} loading={p.loading} onRefresh={p.onRefresh} buttons={buttons} onToggle={p.onToggle} />
          <div className={styles.grid}>
            <ChartRail sections={p.sections} selectedKey={p.selectedKey} onSelect={p.onSelect} currentWatchItem={p.currentWatchItem}
              manualWatchMessage={p.manualWatchMessage} onAddCurrentToWatch={p.onAddCurrentToWatch} onRemoveFromWatch={p.onRemoveFromWatch} />
            <section className={styles.main} aria-label="Chart">
              <Stage d={d} p={p} view={view} show={show} shownLines={shownLines} session={session} />
              <Below d={d} p={p} view={view} why={why} notes={learnNotes(buttons, why)} />
            </section>
            <aside className={`${styles.context} ${styles.side} ui-side-scroll`} aria-label="Context" data-side="context" data-folded={sideOpen ? undefined : 'true'}>
              <button type="button" className={styles.sideFold} aria-expanded={sideOpen} onClick={() => setSideOpen(v => !v)}>Levels, high-low and ideas</button>
              {contextLoading ? <div className={styles.contextLoading} data-testid="live-chart-context-loading" role="status" aria-busy="true">
                {[['Levels', 2], ['High-low', 2], ['Ideas on this chart', 1]].map(([title, lines]) => (
                  <section key={title} className={styles.card} data-loading-card={title}><h2 className={styles.cardHead}>{title}</h2><Loading label={`Loading ${title.toLowerCase()}`} lines={lines} /></section>))}
              </div> : null}
              <LevelsCard show={show} onFocusLevel={p.onFocusLevel} lines={shownLines} mineNotes={d.mineNotes} hasTrade={Boolean(view.trade)} why={why} loading={contextLoading} />
              <HighLowCard facts={session} schedule={d.schedule} freezeKind={view.freezeKind} price={d.lastPrice} timeframe={p.timeframe} loading={contextLoading} closed={d.age?.tone === 'CLOSED'} today={d.intraday ? d.phase?.date || null : null} />
              <ChartMoodCard symbol={view.chartSymbol} />
              <IdeasCard ideas={p.symbolIdeas || []} loading={Boolean(p.symbolIdeasLoading)} problem={p.ideasProblem || ''} />
              {/* last: your leg joins when the positions answer, so its arrival moves no card above it */}
              <TradeCard trade={view.trade} nowMs={p.nowMs} fills={p.fills || []} journalProblem={p.journalProblem || ''}
                samePositions={p.samePositions || null} onSelect={p.onSelect} positionsProblem={p.positionsProblem || ''} />
            </aside>
          </div>
        </div>
      </DrawerProvider>
    </main>
  );
}
