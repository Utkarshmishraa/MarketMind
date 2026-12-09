'use client';
// T-4237 (owner 19 Nov 2026: 'when we get an idea on screen we see almost all the details but the chart snippet is missing,
// telling where and when the breakout or breakdown happened; when I enter without checking the chart I feel the system gave
// the alert too late and the option rebounds from there'): the small signal chart of an idea. It draws the last candles of
// the underlying at the candle length the rule used (and the option contract's below it when it has candles), the signal
// candle marked, the level that broke, the entry zone, the stop (now and where it started), the targets and a 'now' mark;
// under it the rule and the one line: signal time and candle, alert time and lag, the move since, and the late word.
// Data: the Charts page's own read (use-chart-view.js, GET /zerodha/chart/view: one read for the pair), the same chart
// library loader (lib/chart-library.js). Off-market it shows the last session's candles and says so. No controls: a small
// picture, read-only. Every figure and word comes from the idea's served `trigger` block (core/ideas/desk_view_trigger.py);
// the model (./snippet-model.js) only picks the candles and lines. Nothing here places or suggests an order.
import {useEffect, useMemo, useRef, useState} from 'react';
import ReadError from '@/components/ui/ReadError';
import {useAgeNow} from '@/components/ui/use-now';
import {LAYOUT} from '@/lib/ui-layout.js';
import {loadChartLibrary} from '@/lib/chart-library';
import {candleColors, chartColor, chartPalette} from '@/lib/chart-palette';
import {istDateTimeLong, istTickFormatter} from '@/lib/ist-format';
import {lastGoodText} from '@/lib/read-failure';
import {cleanHistory} from './pane-data';
import {withWhitespace, alignedTimes} from './pairing';
import {candlesSessionWords} from './quick-view-model';
import {SNIPPET_RANGE, paneLines, snippetRead, snippetWindow, snippetWords, spreadLabels} from './snippet-model';
import {useChartView} from './use-chart-view';
import styles from './TriggerSnippet.module.css';

const SECONDS = {minute: 60, '3minute': 180, '5minute': 300, '10minute': 600, '15minute': 900, '30minute': 1800, '60minute': 3600};
const REACH_NOT = new Set(['t2', 't3']);   // far targets are drawn when in range but never stretch the price scale

/** One pane: candles with the signal candle highlighted, the pane's price lines and the signal / now marks. */
function SnippetPane({candles, signalTime, nowTime, lines, down, height, label}) {
  const ref = useRef(null);
  const [tags, setTags] = useState([]);   // the line labels, placed so none overlaps (spreadLabels)
  const key = `${candles.length}:${candles[0]?.time}:${candles.at(-1)?.time}:${candles.at(-1)?.close}:${signalTime}:${lines.map(l => `${l.id}@${l.price}`).join('|')}`;
  useEffect(() => {
    let disposed = false, cleanup = null;
    (async () => {
      let mod;
      try { mod = await loadChartLibrary(); } catch { return; }
      const el = ref.current;
      if (disposed || !el) return;
      const {createChart, CandlestickSeries, createSeriesMarkers} = mod;
      const pal = chartPalette();
      const chart = createChart(el, {
        layout: {background: {color: pal.plot}, textColor: pal.text, fontFamily: pal.font, fontSize: pal.fontPx},
        grid: {vertLines: {color: pal.grid}, horzLines: {color: pal.grid}},
        rightPriceScale: {borderColor: pal.grid}, handleScroll: false, handleScale: false, crosshair: {mode: 1},
        timeScale: {borderColor: pal.grid, timeVisible: true, secondsVisible: false, tickMarkFormatter: istTickFormatter, rightOffset: 2},
        localization: {timeFormatter: t => istDateTimeLong(new Date(Number(t) * 1000), true)},
        width: el.clientWidth, height,
      });
      const reach = lines.filter(l => !REACH_NOT.has(l.id)).map(l => l.price);
      const series = chart.addSeries(CandlestickSeries, {...candleColors(pal),
        autoscaleInfoProvider: original => {
          const r = original();
          if (!r || !reach.length) return r;
          return {...r, priceRange: {minValue: Math.min(r.priceRange.minValue, ...reach), maxValue: Math.max(r.priceRange.maxValue, ...reach)}};
        }});
      const mark = chartColor('dec');
      series.setData(candles.map(c => (c.whitespace || c.time !== signalTime ? c : {...c, color: mark, borderColor: mark, wickColor: mark})));
      lines.forEach(l => series.createPriceLine({price: l.price, color: chartColor(l.tone), lineWidth: 1, lineStyle: l.dashed ? 2 : 0,
        axisLabelVisible: false, title: ''}));
      if (createSeriesMarkers) {
        const marks = [];
        if (signalTime !== null) marks.push({time: signalTime, position: down ? 'aboveBar' : 'belowBar', color: mark, shape: down ? 'arrowDown' : 'arrowUp', text: 'Signal'});
        if (nowTime !== null && nowTime !== signalTime) marks.push({time: nowTime, position: down ? 'belowBar' : 'aboveBar', color: chartColor('muted'), shape: 'circle', text: 'now'});
        createSeriesMarkers(series, marks.sort((a, b) => a.time - b.time));
      }
      chart.timeScale().fitContent();
      // every line is named at the right edge, at its price; labels that would sit on each other are spread apart
      const place = () => {
        const right = chart.priceScale('right').width();
        const at = lines.map(l => ({id: l.id, y: series.priceToCoordinate(l.price)})).filter(t => Number.isFinite(t.y));
        const spread = spreadLabels(at, {gap: LAYOUT.snippet.labelH, min: LAYOUT.snippet.labelH / 2, max: height - LAYOUT.snippet.labelH / 2});
        if (!disposed) setTags(lines.flatMap(l => { const t = spread.find(s => s.id === l.id); return t ? [{...l, y: t.y, right}] : []; }));
      };
      place();
      chart.timeScale().subscribeVisibleLogicalRangeChange(place);
      const ro = new ResizeObserver(() => { chart.applyOptions({width: el.clientWidth}); place(); });
      ro.observe(el);
      cleanup = () => { ro.disconnect(); chart.remove(); };
    })();
    return () => { disposed = true; cleanup?.(); };
  }, [key, height]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the pane's height is set on the element itself (the chart library sizes its canvas from it), from layout.json
  const place = el => { ref.current = el; if (el) el.style.height = `${height}px`; };
  return <div className={styles.frame}>
    <div ref={place} className={styles.pane} role="img" aria-label={label} data-testid="trigger-snippet-pane" />
    <div className={styles.tags} aria-hidden="true" data-testid="trigger-snippet-labels">
      {tags.map(t => <span key={t.id} className={styles.tag} data-line={t.id}
        style={{top: t.y, right: t.right + 2, height: LAYOUT.snippet.labelH, '--tag': chartColor(t.tone)}}>{t.title}</span>)}
    </div>
  </div>;
}

/** The two plain lines under the chart and the late word (the idea's own rule, served). */
export function SnippetWords({trigger, compact = false}) {
  const w = snippetWords(trigger);
  return <div className={styles.words} data-compact={compact ? 'true' : undefined}>
    <p className={styles.rule} data-testid="trigger-rule">{w.rule}</p>
    <p className={styles.signal} data-testid="trigger-signal">{w.signal}
      {w.late ? <span className="ui-chip" data-tone="act" data-testid="trigger-late" title={w.late.why}>{w.late.word}: {w.late.why}</span> : null}</p>
  </div>;
}

/** The snippet of one idea's served `trigger` block. `compact`: the alert row's smaller form. */
export default function TriggerSnippet({trigger, compact = false}) {
  const [extra, setExtra] = useState(false);   // the one switch: the entry zone, the first stop, T3 and the invalidation
  const spec = useMemo(() => snippetRead(trigger), [trigger]);
  const now = useAgeNow();
  const read = useChartView({view: spec?.view || {}, pair: spec?.pair?.mode === 'pair' ? {...spec.pair, main: 'contract'} : null,
    timeframe: spec?.timeframe || '5minute', range: SNIPPET_RANGE, enabled: Boolean(spec)});
  const seconds = SECONDS[spec?.timeframe] || SECONDS['5minute'];
  const height = compact ? LAYOUT.snippet.compactPaneH : LAYOUT.snippet.paneH;
  const panes = useMemo(() => {
    if (!spec || !read.chart) return null;
    const own = cleanHistory(read.chart);
    const top = spec.pair.mode === 'pair' && read.underlying?.status !== 'UNAVAILABLE' ? cleanHistory(read.underlying) : [];
    const lead = top.length ? top : own;   // the window follows the underlying: the breakout is on it
    const win = snippetWindow(lead, trigger, seconds);
    if (!top.length) return {win, rows: [{id: 'single', ...win, lines: paneLines(trigger, spec.pair.mode === 'pair' ? 'contract' : 'single', extra)}]};
    const first = win.candles[0]?.time ?? 0;
    const times = alignedTimes(win.candles);
    const optionRows = own.filter(c => c.time >= first);
    return {win, rows: [{id: 'underlying', ...win, lines: paneLines(trigger, 'underlying', extra)},
      ...(optionRows.length ? [{id: 'contract', ...win, candles: withWhitespace(optionRows.filter(c => times.includes(c.time)), times),
        lines: paneLines(trigger, 'contract', extra)}] : [])]};
  }, [spec, read.chart, read.underlying, trigger, seconds, extra]);
  if (!spec) return <><p className={styles.empty} data-testid="trigger-snippet-empty">No chart can be drawn: this idea stores no contract or symbol to read.</p><SnippetWords trigger={trigger} compact={compact} /></>;
  const down = trigger?.signal?.direction === 'down';
  const session = panes?.win.candles.length ? candlesSessionWords(panes.win.candles, now ?? Date.now()) : '';
  const problems = [];
  if (spec.assumed) problems.push('The candle length of this rule is not stored: 5-minute candles are drawn.');
  if (panes && panes.win.state === 'no-signal') problems.push(`The signal candle is not marked: ${panes.win.why}.`);
  if (spec.pair.mode === 'pair' && read.underlying?.status === 'UNAVAILABLE') problems.push(`The underlying's candles could not be read (${read.underlying.reason || 'unavailable'}).`);
  const minutes = Math.round(seconds / 60);
  return <div className={styles.snippet} data-testid="trigger-snippet" data-state={read.error && !panes ? 'error' : panes?.win.candles.length ? 'ok' : read.loading || read.fetching ? 'loading' : 'empty'}>
    {read.error && !panes ? <ReadError what="the candles for this chart" lastGood={lastGoodText(null)} onRetry={read.refetch} />
      : !panes ? <p className={styles.empty} role="status" data-testid="trigger-snippet-loading">Reading the candles…</p>
        : !panes.win.candles.length ? <p className={styles.empty} data-testid="trigger-snippet-empty">No candles to draw: {panes.win.why}. Candles show once the market has traded.</p>
          : panes.rows.map(r => <SnippetPane key={r.id} candles={r.candles} signalTime={r.signalTime} nowTime={r.nowTime} lines={r.lines} down={down && r.id !== 'contract'}
            height={height} label={`${r.id === 'underlying' ? 'Underlying' : r.id === 'contract' ? 'Option' : 'Price'} candles around the signal`} />)}
    {panes?.win.candles.length ? <p className={styles.caption} data-testid="trigger-snippet-caption">
      {`${session || 'Session'} · ${minutes}-minute candles · ${session && session !== 'Today' ? 'last session, not live' : 'signal candle marked, now at the right'}`}</p> : null}
    {panes?.win.candles.length ? <button type="button" className={styles.more} aria-pressed={extra} onClick={() => setExtra(v => !v)} data-testid="trigger-snippet-more">{extra ? 'Fewer lines' : 'More lines'}</button> : null}
    <SnippetWords trigger={trigger} compact={compact} />
    {problems.map(p => <p key={p} className={styles.note} data-testid="trigger-snippet-note">{p}</p>)}
  </div>;
}
