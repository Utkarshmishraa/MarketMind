import {DrawerProvider, KpiStrip} from '@/components/ui';
import {chartKpis} from './chart-kpis';
// T-398 Live chart: the presentational layer (no effects, no network), so the server renderer and the tests can
// render every state. The chart canvas itself is passed in as `chartSlot` by LiveChart.
import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import Popover from '@/components/ui/Popover';
import styles from './LiveChart.module.css';
import { RANGES, LEVEL_GROUPS, TIMEFRAMES, indicatorColor, rangeForTimeframe } from '@/lib/chart-history';
import { CHART_INDICATORS as INDICATORS } from './catalogue';
import { hmText } from '@/components/dashboard/schedule';
import PairedChart from './PairedChart';
import {
  contractLabel, fmtPrice, fmtQty, istHM, istHMS, lastCandlesRows, readoutText, timeframeButtons, timeframeLabel, TIMEFRAME_FOOTNOTE, MINE_STYLES, INTERVAL_SECONDS,
} from './model';
import { whyTexts } from './teaching';
import { plain } from '@/lib/plain-words';
import { positionPriceStatus } from '../personal/live-prices';
import { SHOW_DEFAULT, SHOW_GROUPS } from './display';
import {stockChoices, stockResultsView} from './stock-search';
import {LAYOUT} from '@/lib/ui-layout.js';
import stopForce from '@/lib/stop-in-force.js';   // T-2050: the one stop of an open leg

// T-1020: the keyboard / mouse hint is the readout's tooltip (it took a full line under the chart)
const KEYS_HINT = "Wheel scrolls the page · Ctrl + wheel zooms · click to focus, Esc releases · drag right for older candles · touch: two fingers pan, long-press shows the crosshair";

const LINE_STYLE_CSS = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];
const PANE_IDS = ['rsi14', 'atr14', 'adx14'];
const AGE_TONE = { LIVE: 'ok', DELAYED: 'action', STALE: 'action', FROZEN: 'action', CLOSED: 'info', UNAVAILABLE: 'critical' };
const LazyOptionAlertWorkspace = lazy(() => import('./OptionAlertWorkspace'));

function OptionAlertDisclosure() {
  const [open, setOpen] = useState(false);
  return <details className={styles.card} data-testid="chart-option-alert-disclosure" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className={styles.railHead}>Option-alert workspace</summary>
    {open ? <Suspense fallback={<p className={styles.dim} role="status">Opening option alerts…</p>}><LazyOptionAlertWorkspace /></Suspense> : null}
  </details>;
}

export function Why({ text, label }) {
  const [open, setOpen] = useState(false);
  return (
    <span className={styles.whyWrap}>
      <button type="button" className={styles.why} aria-expanded={open} aria-label={`why? ${label}`} title={`Why: ${label}`} onClick={() => setOpen(o => !o)}>ⓘ</button>
      {open && <span className={styles.whyText} role="note">{text}</span>}
    </span>
  );
}

// T-1510: the rail is the indices, then the Desk's own list (same lanes, rows and order as the Desk; footer lanes folded)
function Rail({ sections, listError, listLoading = false, selectedKey, onSelect, stockValue, onStockChange, onStockSubmit, stockRef, stockChoices: availableStocks = [], stockListLoading = false, stockListError = '', onStockPick = () => {}, onOpenSection, historyNote = '', currentWatchItem, manualWatchMessage, onAddCurrentToWatch, onRemoveFromWatch }) {
  const [heldSections, setHeldSections] = useState(null);
  const shown = heldSections || sections;
  const stockResults = useMemo(() => stockChoices({items: availableStocks}, stockValue), [availableStocks, stockValue]);
  // T-2170: a short list (layout.json chartSearch.shown) plus "Show more" (chartSearch.step); a new search starts short again
  const {shown: firstShown, step: moreStep} = LAYOUT.chartSearch;
  const [more, setMore] = useState({query: '', shown: firstShown});
  const shownCount = more.query === stockValue ? more.shown : firstShown;
  const stockView = stockResultsView(stockResults, shownCount, moreStep);
  // the list is held still under the pointer, except for the answer the trader asked for by opening a waiting lane
  useEffect(() => { setHeldSections(held => {
    if (!held) return null;
    if (held.some(s => s.pending) && !sections.some(s => s.pending)) return sections;
    const liveWatch = sections.find(s => s.id === 'manual-watch');
    const currentWatch = held.find(s => s.id === 'manual-watch');
    return liveWatch && currentWatch?.items !== liveWatch.items
      ? held.map(s => s.id === 'manual-watch' ? liveWatch : s) : held;
  }); }, [sections]);
  // T-2196: a Desk lane drawn above the search (My trades) says it is reading until the Desk list answers, never "No open trades."
  const section = sec => (sec.lane && listLoading
    ? <details key={sec.id} className={styles.railSection} data-rail={sec.id} open={Boolean(sec.open)}>
      <summary className={styles.railHead}>{sec.title}</summary>
      <p className={styles.dim} role="status">Reading your trades…</p>
    </details>
    : <details key={sec.id} className={styles.railSection} data-rail={sec.id} open={Boolean(sec.open)} data-pending={sec.pending ? 'true' : undefined}
      onToggle={event => { if (event.currentTarget.open) onOpenSection?.(sec); }}>
      {/* T-1698: a lane whose read waits for it to be opened (Finished) shows no final count until then */}
      <summary className={styles.railHead}>{sec.title}<span className={styles.railCount}
        title={sec.pending ? 'Open to read today\'s decided entries' : undefined}>{sec.pending ? `${sec.items.length}+` : sec.items.length}</span></summary>
      {sec.pending && historyNote && <p className={styles.dim} role="status" data-testid="live-chart-history-note">{historyNote}</p>}
      {sec.items.length === 0 && !sec.pending && <p className={styles.dim}>{sec.empty}</p>}
      {items(sec.items)}
    </details>
  );
  // T-2196: everything up to the indices sits above the search (My trades first: railModel), the rest of the Desk list below
  const cut = Math.max(1, shown.findIndex(s => s.id === 'indices') + 1);
  const head = shown.slice(0, cut), tail = shown.slice(cut);
  const release = event => { if (!event.currentTarget.contains(document.activeElement)) setHeldSections(null); };
  const items = rows => <ul className={styles.railList}>
    {rows.map(it => (
      <li key={it.key} data-desk-key={it.deskKey || undefined}>
        <button type="button" className={styles.railItem} aria-current={selectedKey === it.key ? 'true' : undefined} onClick={() => onSelect(it)}>
          <span className={styles.railLabel}>{it.label}</span>
          {it.sub && <small className={styles.dim} title={plain(it.sub).title}>{plain(it.sub).text}</small>}
          {/* T-2152: Ready to take / Watch only say why, in the Desk's words */}
          {it.verdict ? <small className={styles.dim} data-rail-verdict="">{it.verdict}</small> : null}
        </button>
        {it.kind === 'watch' ? <button type="button" className={styles.watchRemove} aria-label={`Remove ${it.label} from manual watch`} onClick={() => onRemoveFromWatch(it.key)}>Remove</button> : null}
      </li>
    ))}
  </ul>;
  return (
    <nav className={`${styles.rail} ${styles.side}`} aria-label="Symbols" data-side="rail"
      onPointerEnter={() => setHeldSections(current => current || sections)} onPointerLeave={release}
      onFocusCapture={() => setHeldSections(current => current || sections)}
      onBlurCapture={event => { if (!event.currentTarget.contains(event.relatedTarget)) setHeldSections(null); }}>
      {head.map(section)}
      {/* T-1510: the symbol search sits under the indices and the rest of the Desk list comes last, drawn once its read
          answered; T-2196: My trades leads the rail, drawn from the first paint with a reading line until the list answers */}
      <form className={styles.stockForm} onSubmit={onStockSubmit} role="search">
        <label htmlFor="live-chart-stock" className={styles.railHead}>Search stocks <kbd>Ctrl K</kbd></label>
        <div className={styles.row}>
          <input id="live-chart-stock" type="search" ref={stockRef} value={stockValue} maxLength={30} placeholder="Type a symbol or company" onChange={onStockChange} autoComplete="off" aria-controls="chart-stock-results" />
          <button type="submit" className={styles.btn}>Go</button>
        </div>
        <div className={styles.stockResults} id="chart-stock-results" data-testid="chart-stock-results">
          {stockListLoading ? <p className={styles.dim} role="status">Loading stocks…</p>
            : stockListError ? <p className={styles.dim} role="status">{stockListError}</p>
              : stockResults.length ? <><ul className={styles.stockList} aria-label="Available stocks">{stockView.visible.map(item => <li key={item.symbol}>
                <button type="button" className={styles.stockChoice} onClick={() => onStockPick(item.symbol)}><strong>{item.symbol}</strong>{item.companyName ? <small>{item.companyName}</small> : null}</button>
              </li>)}</ul>
                {stockView.hidden > 0 ? <p className={styles.stockMore} data-testid="chart-stock-more">
                  <button type="button" className={styles.stockMoreBtn} onClick={() => setMore({query: stockValue, shown: shownCount + moreStep})}>Show {stockView.next} more</button>
                  <span className={styles.dim}>{stockView.hidden} more · type to narrow</span>
                </p> : null}</>
                : <p className={styles.dim} role="status">{stockValue.trim() ? 'No stocks match.' : 'No stocks listed.'}</p>}
        </div>
      </form>
      <div className={styles.watchTools} data-testid="manual-watch-tools">
        {/* drawn from the first paint (disabled until a chart is chosen) so its arrival never moves the rail (T-1648) */}
        <button type="button" className={styles.btn} onClick={onAddCurrentToWatch} disabled={!currentWatchItem}>Add current chart to manual watch</button>
        <span className={styles.dim}>Saved on this browser · watch only; never approval.</span>
        {manualWatchMessage ? <span className={styles.dim} role="status">{manualWatchMessage}</span> : null}
      </div>
      {listError && <p className={styles.dim} role="status" data-testid="live-chart-list-error">{listError}</p>}
      {listLoading ? <p className={styles.dim} role="status" data-testid="live-chart-list-loading">Loading the Desk list…</p> : tail.map(section)}
    </nav>
  );
}

// T-1142 (owner 20 Oct: "dropdown for time frame instead of utilizing full space on top and also move indicators and
// other tools to top of the chart"): one compact row of controls on top of the chart.

// T-1510 (owner 23 Oct 22:30: "simplify the selectors and other indicators on chart"): one row a trader uses: the
// timeframe (it drives both panes; a timeframe the range cannot give picks a range that can), the switches read most
// (VWAP, EMA 20, volume, previous-day high / low, MIA levels, your levels) and ONE More menu for the rest (range, the
// other indicators and level groups, labels, session markers, refresh). Nothing is offered twice.
export const QUICK_SWITCHES = [
  { id: 'vwap', kind: 'ind', label: 'VWAP' },
  { id: 'ema20', kind: 'ind', label: 'EMA 20' },
  { id: 'volume', kind: 'ind', label: 'Volume' },
  { id: 'prev', kind: 'group', label: 'Prev day H/L', title: 'Previous day high, low and close' },
  { id: 'ideas', kind: 'show', label: 'MIA levels', title: 'MIA idea levels and the rule stop / targets of your trade' },
  { id: 'mine', kind: 'show', label: 'Your levels', title: 'Your fills, your own stop and your broker GTT' },
];
const QUICK_IDS = new Set(QUICK_SWITCHES.map(s => s.id));

function Toolbar({ view, d, liveStatus, range, onRange, timeframe, onTimeframe, loading, onRefresh, show = SHOW_DEFAULT, onToggleShow,
  indOn, onToggleInd, onAllOff, groupsOn, onToggleGroup, why }) {
  const unavailable = id => (d && (id === 'vwap' || id === 'volume') && d.indexSeries ? 'indices have no traded volume' : '');
  const pressed = s => (s.kind === 'ind' ? !!indOn?.[s.id] && !unavailable(s.id) : s.kind === 'group' ? !!groupsOn?.[s.id] : !!show[s.id]);
  const toggle = s => (s.kind === 'ind' ? onToggleInd?.(s.id) : s.kind === 'group' ? onToggleGroup?.(s.id) : onToggleShow?.(s.id));
  const moreOn = (indOn ? INDICATORS.filter(i => !QUICK_IDS.has(i.id) && indOn[i.id]).length : 0)
    + (groupsOn ? LEVEL_GROUPS.filter(g => g.id !== 'idea' && !QUICK_IDS.has(g.id) && groupsOn[g.id]).length : 0);
  return (
    <div className={styles.toolbar} data-testid="live-chart-toolbar">
      <h2 className={styles.symbol} title={view.title}>{view.title}</h2>
      <label className={styles.segWrap}><span className={styles.segLabel}>Timeframe</span>
        <select className={styles.select} aria-label="Timeframe" value={timeframe} onChange={e => onTimeframe(e.target.value)} data-testid="live-chart-timeframe">
          {TIMEFRAMES.map(t => <option key={t.id} value={t.id}>{timeframeLabel(t.id).split(' (')[0]}</option>)}
        </select></label>
      <div className={styles.quick} role="group" aria-label="On the chart" data-testid="live-chart-quick">
        {QUICK_SWITCHES.map(s => {
          const off = s.kind === 'ind' ? unavailable(s.id) : '';
          return <button key={s.id} type="button" data-quick={s.id} data-ind={s.kind === 'ind' ? s.id : undefined} aria-pressed={pressed(s)}
            aria-disabled={off ? 'true' : undefined} title={off || s.title || undefined} onClick={() => { if (!off) toggle(s); }}>{s.label}</button>;
        })}
      </div>
      {/* 22 Oct night: the late-arriving price pill sits AFTER the fixed controls, so nothing moves under the pointer while
          data loads (root cause of the T-1147 gate flake) */}
      {d ? <span className={styles.pill} data-tone={AGE_TONE[d.age.tone]} data-age={d.age.tone} data-stream-status={liveStatus || 'CONNECTING'} data-testid="live-chart-last-price" title={[`Last ${d.lastPrice === null ? "—" : fmtPrice(d.lastPrice)} · ${d.age.text}`, d.age.title].filter(Boolean).join(" · ")}>
        Last {d.lastPrice === null ? '—' : fmtPrice(d.lastPrice)} · {d.age.text}</span>
        : <span className={styles.pill} data-age="loading" data-testid="live-chart-last-price" title="Loading the chart data">Last — · loading</span>}
      <span className={styles.grow} />
      {/* the shared Popover (ui/Popover.jsx): Esc closes it and returns focus, a press outside closes it, it floats above
          the cards (live f314c097: the old Levels menu stayed open). keepMounted: its controls stay in the page */}
      <Popover label="More chart settings" title="Range, the other indicators and level groups, labels, sessions, refresh"
        trigger={<>More{moreOn ? <span className={styles.menuCount}> {moreOn} on</span> : null}</>} triggerClassName={styles.moreBtn}
        wrapClassName={styles.moreWrap} wrapProps={{'data-testid': 'live-chart-more-menu'}} panelClassName={styles.morePanel}
        role="group" align="end" width={380} keepMounted>
        <span className={styles.toolPanel}>
          <section className={styles.card} aria-label="Range">
            <label className={styles.segWrap}><span className={styles.segLabel}>Range</span>
              <select className={styles.select} aria-label="Range" value={range} onChange={e => onRange(e.target.value)} data-testid="live-chart-range">
                {RANGES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
              </select></label>
            <button type="button" className={`${styles.btn} ${styles.refreshBtn}`} onClick={onRefresh} aria-busy={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
          </section>
          {onToggleInd && (d ? <IndicatorsCard indOn={indOn} onToggle={onToggleInd} onAllOff={onAllOff} rules={d.rules} why={why} indexSeries={d.indexSeries} />
            : <p className={styles.menuNote}>Indicators appear when the chart data has loaded.</p>)}
          {onToggleGroup && <LevelGroups groupsOn={groupsOn} onToggle={onToggleGroup} why={why} />}
          {onToggleShow && (
            <section className={styles.card} aria-label="Show on the chart">
              <ul className={styles.toggles}>
                {SHOW_GROUPS.map(g => <li key={g.id}><button type="button" className={styles.chip} data-show={g.id} title={g.title} aria-pressed={!!show[g.id]} onClick={() => onToggleShow(g.id)}>{g.label}</button></li>)}
              </ul>
            </section>
          )}
        </span>
      </Popover>
    </div>
  );
}

// T-610: the timeframe reasons are prose, so they sit under the chart (aria-describedby still points at them).
function TimeframeWhy({ range }) {
  // T-1510: every timeframe can be picked; one the range cannot give switches the range, and says why
  const off = timeframeButtons(range).filter(t => !t.ok);
  const rangeLabel = id => RANGES.find(r => r.id === id)?.label || id;
  return (
    <div className={styles.tfWhy} data-testid="live-chart-tf-why">
      {off.map(t => <span key={t.id} id={`tf-why-${t.id}`} data-tf-reason={t.id}>
        {`${t.label.split(' (')[0]} switches the range to ${rangeLabel(rangeForTimeframe(t.id, range))} (${t.reason.split(': ').slice(1).join(': ').split(';')[0]}).`}</span>)}
      <span>{TIMEFRAME_FOOTNOTE}</span>
    </div>
  );
}

function IndicatorsCard({ indOn, onToggle, onAllOff, rules, why, indexSeries }) {
  const reasonFor = id => indexSeries && (id === 'volume' || id === 'vwap')
    ? {ok: false, reason: 'indices have no traded volume'}
    : (id === 'volume' ? rules.volume : id === 'vwap' ? (rules.vwap.ok ? rules.other : rules.vwap) : rules.other);
  const whyKey = id => (id.startsWith('ema') ? 'ema' : id);
  const shown = INDICATORS.filter(i => !QUICK_IDS.has(i.id));   // T-1510: the quick switches are not repeated here
  const reasons = indexSeries ? [] : [...new Set(shown.map(i => reasonFor(i.id)).filter(r => !r.ok).map(r => r.reason))];
  return (
    <section className={styles.card} aria-labelledby="live-chart-ind">
      <h2 id="live-chart-ind" className={styles.cardHead}>Indicators <span className={styles.dim}>closed candles only</span></h2>
      <ul className={styles.toggles}>
        {shown.map(i => {
          const r = reasonFor(i.id);
          return (
            <li key={i.id}>
              <button type="button" className={styles.chip} aria-pressed={!!indOn[i.id] && r.ok} aria-disabled={r.ok ? undefined : 'true'}
                data-off={r.ok ? undefined : 'true'} data-ind={i.id}
                title={indexSeries && (i.id === 'volume' || i.id === 'vwap') ? 'indices have no traded volume' : undefined}
                onClick={() => { if (r.ok) onToggle(i.id); }}>
                <i className={styles.swatch} style={{ borderTopColor: indicatorColor(i) }} />{i.label}{r.ok ? '' : ' (unavailable)'}
              </button>
              {(i.id === 'ema9' || !i.id.startsWith('ema')) && <Why label={i.label} text={why[whyKey(i.id)]} />}
            </li>
          );
        })}
        <li><button type="button" className={styles.chip} onClick={onAllOff}>All off</button></li>
      </ul>
      {reasons.map(r => <p key={r} className={styles.reason} data-ind-reason>{r}</p>)}
    </section>
  );
}

function LevelGroups({ groupsOn, onToggle, why }) {
  const groups = LEVEL_GROUPS.filter(g => g.id !== 'idea' && !QUICK_IDS.has(g.id));
  return (
    <section className={styles.card} aria-labelledby="live-chart-lvg">
      <h2 id="live-chart-lvg" className={styles.cardHead}>Level groups <span className={styles.dim}>read-only</span> <Why label="levels" text={why.levels} /></h2>
      <ul className={styles.toggles}>
        {groups.map(g => (
          <li key={g.id}><button type="button" className={styles.chip} aria-pressed={!!groupsOn[g.id]} title={g.label}
            onClick={() => onToggle(g.id)}>{g.label.split(' (')[0]}</button></li>
        ))}
      </ul>
    </section>
  );
}

function LevelsCard({ groupsOn, show, onFocusLevel, lines, mineNotes, hasTrade, why, trendReason = '' }) {
  return (
    // T-1394 (t617 axe "scrollable-region-focusable"): in the context column this card scrolls (overflow-y auto) and,
    // with no level drawn, holds no button, so a keyboard user could not scroll it; the card itself takes focus
    <section className={styles.card} aria-labelledby="live-chart-lv" tabIndex={0}>
      <h2 id="live-chart-lv" className={styles.cardHead}>Levels <span className={styles.dim}>read-only · groups in the Levels menu</span></h2>
      <ul className={styles.levelList} aria-label="Levels drawn">
        {lines.length === 0 && <li className={styles.dim}>No levels drawn. Switch a level group on in the Levels menu.</li>}
        {lines.map(l => (
          <li key={l.id} data-group={l.group}>
            <button type="button" className={styles.levelButton} data-testid="live-chart-level" aria-label={`Focus chart on ${l.title} at ${fmtPrice(l.price)}`} onClick={() => onFocusLevel(l)}>
              <i className={styles.swatch} style={{ borderTopColor: l.color, borderTopStyle: LINE_STYLE_CSS[l.lineStyle] || 'solid', borderTopWidth: (l.lineWidth || 1) + 1 }} />
              <span className={styles.levelName}><span className={styles.num}>{l.title}</span>
                {l.source ? <small className={styles.levelSource} data-testid="live-chart-level-source">{l.source}</small> : null}</span>
              <span className={styles.levelPrice}>{fmtPrice(l.price)}</span>
            </button>
          </li>
        ))}
      </ul>
      {hasTrade && show?.mine && mineNotes.map(n => <p key={n} className={styles.reason} data-mine-note>{n}</p>)}
      {hasTrade && <p className={styles.dim}>My trade lines are drawn {styleWord(MINE_STYLES.avg)} in the text colour, stops red and targets green; market levels are grey dashes. <Why label="open average and first entry" text={why.average} /></p>}
      {groupsOn.trend !== false && trendReason && <p className={styles.reason} data-testid="live-chart-trend-reason">{trendReason}</p>}
    </section>
  );
}
const styleWord = s => (s.lineStyle === 0 ? 'solid' : 'dashed');

// T-1142: the space the toggles used now shows the shown session in numbers, from closed candles (never a signal).
export function sessionFacts(closed, indexSeries = false, timeframe = '5minute') {
  const bars = (closed || []).filter(c => c && Number.isFinite(c.time));
  if (!bars.length) return null;
  const dayOf = c => Math.floor((c.time + 19800) / 86400);   // IST calendar day
  const last = dayOf(bars.at(-1));
  const today = bars.filter(c => dayOf(c) === last);
  const open = Number(today[0].open), close = Number(today.at(-1).close);
  const high = Math.max(...today.map(c => Number(c.high))), low = Math.min(...today.map(c => Number(c.low)));
  const volume = indexSeries ? null : today.reduce((sum, c) => sum + (Number(c.volume) || 0), 0);
  return { open, high, low, close, change: close - open, pct: open ? ((close - open) / open) * 100 : null, range: high - low,
    candles: today.length, from: istHM(today[0].time), to: istHM(today.at(-1).time + (INTERVAL_SECONDS[timeframe] || 0)), volume };
}

function SessionCard({ facts, indexSeries }) {
  const sign = x => (x > 0 ? '+' : '');
  return (
    <section className={styles.card} aria-labelledby="live-chart-sess" data-testid="live-chart-session-facts">
      <h2 id="live-chart-sess" className={styles.cardHead}>Shown session <span className={styles.dim}>closed candles · not a signal</span></h2>
      {!facts ? <p className={styles.dim}>No closed candles yet.</p> : (
        <dl className={styles.kv}>
          <div><dt>Open</dt><dd className={styles.num}>{fmtPrice(facts.open)}</dd></div>
          <div><dt>High / low</dt><dd className={styles.num}>{fmtPrice(facts.high)} / {fmtPrice(facts.low)}</dd></div>
          <div><dt>Last close</dt><dd className={styles.num}>{fmtPrice(facts.close)}</dd></div>
          <div><dt>From open</dt><dd className={styles.num} data-dir={facts.change > 0 ? 'up' : facts.change < 0 ? 'down' : undefined}>
            {sign(facts.change)}{fmtPrice(facts.change)}{facts.pct === null ? '' : ` (${sign(facts.pct)}${facts.pct.toFixed(2)}%)`}</dd></div>
          <div><dt>Range</dt><dd className={styles.num}>{fmtPrice(facts.range)}</dd></div>
          <div><dt>Candles</dt><dd className={styles.num}>{facts.candles} · {facts.from}–{facts.to} IST</dd></div>
          <div><dt>Volume</dt><dd className={styles.num}>{indexSeries ? 'n/a (index)' : fmtQty(facts.volume)}</dd></div>
        </dl>
      )}
    </section>
  );
}

// T-1327 / batch 2 review #2: the price word and age of your leg, the same words as Trades (live-prices.js
// positionPriceStatus: 'live' only while fresh at the app's one clock, else 'last trade' with its age); the label is the title
function PositionPriceWord({ trade, nowMs }) {
  const status = positionPriceStatus(trade, null, Number.isFinite(nowMs) ? nowMs : Date.now());
  return <small title={status.title}>{status.text}</small>;
}

function OnSymbolCard({ view, fills, fillsAsOfText, symbolIdeas, lastPrice, nowMs }) {
  const t = view.trade;
  return (
    <section className={styles.card} aria-labelledby="live-chart-on">
      <h2 id="live-chart-on" className={styles.cardHead}>On this symbol</h2>
      {t ? (
        <>
          <p className={styles.strong}>{contractLabel(t)}</p>
          <dl className={styles.kv}>
            <div><dt>Position</dt><dd>{t.side} {fmtQty(t.quantity)} · {t.status === 'OPEN' ? 'open' : 'closed today'}</dd></div>
            <div><dt>{t.status === 'OPEN' ? 'Open average' : 'Entry average'}</dt><dd>{fmtPrice(t.status === 'OPEN' ? t.avg_price : (t.entry_price ?? t.avg_price))}</dd></div>
            <div><dt>First entry (anchor)</dt><dd>{fmtPrice(t.anchor_entry)}</dd></div>
            {t.status === 'CLOSED' && <div><dt>Exit average</dt><dd>{fmtPrice(t.exit_price)}</dd></div>}
            {/* T-1327: the one price block of this leg (the Desk shows the same): its price, source label and age */}
            {t.status === 'OPEN' && t.price && Number.isFinite(Number(t.price.ltp)) ? <div data-testid="live-chart-position-price"><dt>Price</dt><dd>{fmtPrice(t.price.ltp)} <PositionPriceWord trade={t} nowMs={nowMs} /></dd></div> : null}
            {/* T-2050: the stop in force first (your plan > your GTT > MIA rule, with its source); MIA's levels stay as reference */}
            {t.status === 'OPEN' && t.level_sources?.in_force ? <div data-testid="live-chart-stop-in-force"><dt>Stop in force</dt><dd>{stopForce.stopInForce(t).text || 'none set'}</dd></div> : null}
            <div><dt>{t.level_sources ? 'MIA stop at entry' : 'Stop at entry'}</dt><dd>{fmtPrice(t.levels_at_entry?.stop ?? t.level_sources?.mia?.initial_stop ?? (t.levels?.status === 'AVAILABLE' ? t.levels?.stop : null))}</dd></div>
            <div><dt>{t.level_sources ? 'MIA stop now' : 'Stop now'}</dt><dd>{fmtPrice(t.level_sources ? t.level_sources.mia?.stop : t.levels?.current_stop)}</dd></div>
            {t.level_sources?.yours && (Number.isFinite(Number(t.level_sources.yours.gtt_stop)) || Number.isFinite(Number(t.level_sources.yours.gtt_target)) || Number.isFinite(Number(t.level_sources.yours.own_stop))) ? <div data-testid="live-chart-your-levels"><dt>Yours</dt><dd>{[
              Number.isFinite(Number(t.level_sources.yours.gtt_stop)) ? `GTT stop ${fmtPrice(t.level_sources.yours.gtt_stop)}` : null,
              Number.isFinite(Number(t.level_sources.yours.gtt_target)) ? `GTT target ${fmtPrice(t.level_sources.yours.gtt_target)}` : null,
              Number.isFinite(Number(t.level_sources.yours.own_stop)) ? `own stop ${fmtPrice(t.level_sources.yours.own_stop)}` : null].filter(Boolean).join(' · ')}</dd></div> : null}
            <div><dt>P&amp;L</dt><dd>{t.status === 'OPEN' ? fmtPrice(t.pnl) : fmtPrice(t.realised)} <small>gross, before charges</small></dd></div>
            <div><dt>Basis</dt><dd title={plain(t.avg_basis || t.pnl_basis).title}>{plain(t.avg_basis || t.pnl_basis).text || 'UNKNOWN'}</dd></div>
          </dl>
          <h3 className={styles.h3}>Fills <small className={styles.dim}>{fillsAsOfText}</small></h3>
          {fills.length === 0 ? <p className={styles.dim}>No fills of this leg in the trade journal.</p> : (
            <ul className={styles.fillList}>
              {fills.map(f => <li key={`${f.trade_id}-${f.sec}`} className={styles.num}>{istHMS(f.sec)} · {f.side === t.side ? '' : 'exit '}{f.side} {fmtQty(f.quantity)} @ {fmtPrice(f.price)}</li>)}
            </ul>
          )}
          <p><a href="/personal-trades">Open in Trades</a></p>
        </>
      ) : <p className={styles.dim}>No trade of yours on this symbol today.</p>}
      {symbolIdeas.length > 0 && (
        <>
          <h3 className={styles.h3}>Ideas</h3>
          <ul className={styles.fillList}>
            {symbolIdeas.map(i => <li key={i.id ?? i.symbol}>{i.kind === 'OPTION' ? 'Option idea' : 'Stock idea'} · {String(i.status || '').toLowerCase()}{i.underlying_invalidation != null ? ` · invalidation ${fmtPrice(i.underlying_invalidation)} (underlying)` : ''}</li>)}
          </ul>
          <p><a href="/orchestrator">Open the desk</a></p>
        </>
      )}
      {lastPrice !== null && <p className={styles.dim}>Last print {fmtPrice(lastPrice)} ({view.basis}).</p>}
    </section>
  );
}

function CandleTable({ closed, lines, timeframe, indexSeries }) {
  const rows = lastCandlesRows(closed, 20);
  return (
    <div className={styles.tables} data-testid="live-chart-table">
      <table className={styles.table}>
        <caption>Levels drawn</caption>
        <thead><tr><th scope="col">Level</th><th scope="col">Price</th></tr></thead>
        <tbody>{lines.map(l => <tr key={l.id}><td>{l.title}</td><td className={styles.num}>{fmtPrice(l.price)}</td></tr>)}</tbody>
      </table>
      <table className={styles.table}>
        <caption>Last {rows.length} closed candles ({timeframeLabel(timeframe)}), newest first</caption>
        <thead><tr><th scope="col">Time</th><th scope="col">Open</th><th scope="col">High</th><th scope="col">Low</th><th scope="col">Close</th><th scope="col">Volume</th></tr></thead>
        <tbody>{rows.map(c => (
          <tr key={c.time}><td>{readoutText(c, timeframe, { index: indexSeries }).split(' · ')[0]}</td><td className={styles.num}>{fmtPrice(c.open)}</td><td className={styles.num}>{fmtPrice(c.high)}</td>
            <td className={styles.num}>{fmtPrice(c.low)}</td><td className={styles.num}>{fmtPrice(c.close)}</td><td className={styles.num}>{indexSeries ? 'n/a (index)' : fmtQty(c.volume)}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/**
 * Props: d (deriveChart output), view, sections, selectedKey, range, timeframe, pair, peerLevels, indOn, groupsOn, loading, note,
 * readout, showTable, symbolIdeas, chartSlot, ariaLabel and the handlers.
 */
export function LiveChartView(p) {
  const { d, view } = p;
  const [sideOpen, setSideOpen] = useState(false);
  const why = whyTexts({ freezeStart: hmText(p.d.times?.indexFrozen?.[0] ?? p.d.times?.auction?.[0]), freezeEnd: hmText(p.d.times?.indexFrozen?.[1] ?? p.d.times?.auction?.[1]), foClose: hmText(p.d.times?.foCont?.[1]) });
  const z = d.zones.at(-1);
  const show = p.show || SHOW_DEFAULT;
  const shownLines = p.shownLines || d.lines;   // T-521: the lists name only the lines the "Show:" toggles leave on the chart
  const panes = PANE_IDS.filter(id => p.indOn[id] && d.rules.other.ok).length;
  // T-1403 P8 (T-1394 3.2, 6.5): the one template's KPI strip over the chart workspace; the KPIs open the one drawer
  const firstLoad = d.empty?.kind === 'loading' || (d.closed.length > 0 && p.painted === false);   // T-1648
  const kpis = chartKpis({ d, view, staleSeconds: p.staleSeconds, loading: p.loading || d.empty?.kind === 'loading' });
  return (
    <div className={`ui-page ${styles.page}`} data-ui-page="Charts" data-kpis="yes">
    <DrawerProvider>
    {/* the page name sits outside the chart's scroll box (t617: a hidden heading must not escape its scroller) */}
    <h1 className="ui-sr">Charts</h1>
    <KpiStrip kpis={kpis} label="Charts: key figures" />
    {/* T-1648 (smoke of 387f5b60: Charts CLS 0.141): until this chart's first history answers, its pane, the notes under it
        and the context cards are laid out hidden under the loading line; the notes that come with the candles (Kite
        expired, weekend, the closing auction) then never shrink a drawn chart or move the readout row */}
    <div className={styles.root} data-testid="chart" data-first-load={firstLoad ? (p.pair ? p.pair.main : 'single') : undefined}>
      {/* T-1141: session, Kite and read-only state live once in the app shell; T-1142: one compact toolbar row */}
      <Toolbar view={view} d={d} liveStatus={p.liveStatus} range={p.range} onRange={p.onRange} timeframe={p.timeframe}
        onTimeframe={p.onTimeframe} loading={p.loading} onRefresh={p.onRefresh} show={show} onToggleShow={p.onToggleShow}
        indOn={p.indOn} onToggleInd={p.onToggleInd} onAllOff={p.onAllOff} groupsOn={p.groupsOn} onToggleGroup={p.onToggleGroup} why={why} />
      <div className={styles.grid}>
        <Rail sections={p.sections} listError={p.listError} listLoading={p.listLoading} selectedKey={p.selectedKey} onSelect={p.onSelect} stockValue={p.stockValue}
          onStockChange={p.onStockChange} onStockSubmit={p.onStockSubmit} stockRef={p.stockRef} onOpenSection={p.onOpenSection} historyNote={p.historyNote}
          stockChoices={p.stockChoices} stockListLoading={p.stockListLoading} stockListError={p.stockListError} onStockPick={p.onStockPick}
          currentWatchItem={p.currentWatchItem} manualWatchMessage={p.manualWatchMessage} onAddCurrentToWatch={p.onAddCurrentToWatch} onRemoveFromWatch={p.onRemoveFromWatch} />
        <section className={styles.main} aria-label="Chart">
          {/* T-610/T-641: controls live in one full-width row above the grid; only an honest empty state may precede
              the chart. Every other note sits below the chart. */}
          <div className={styles.stage} data-testid="live-chart-stage">
            {d.empty && <div className={`${styles.banner} ${styles.slim} ${styles.emptyOverlay}`} data-kind={d.empty.kind} data-testid="live-chart-empty" role={d.empty.kind === 'kite' || d.empty.kind === 'error' ? 'alert' : 'status'}>
              {d.empty.text}{d.empty.retry && <> <button type="button" className={styles.btn} onClick={p.onRefresh} disabled={p.loading}>Retry</button></>}{d.empty.reconnect && <> <a href="/system">Open System</a></>}
            </div>}
            <div className={`${styles.frame} ${p.pair ? styles.pairedFrame : ''}`} data-panes={panes} data-focused-level={p.focusedLevel || undefined} data-live-candle={p.liveCandleTime || undefined} data-live-ohlc={p.liveOhlc} data-trend={p.trendState || undefined}
              data-session-divider={p.sessionDividerDate || undefined} data-ema20-points={p.d.indicators.ema20?.filter(value => value !== null).length || 0} data-testid="live-chart-frame">
              {/* T-1510: the one paired chart; the main chart is its contract pane (a leg, an idea's option, a typed symbol; a
                  stock or index is one pane), the underlying pane reads its own candles on the same timeframe */}
              {p.decided === false ? <p className="ui-state" role="status" data-testid="live-chart-opening">Opening your chart…</p> : <PairedChart pair={p.pair || { mode: 'single', single: { symbol: view.chartSymbol, exchange: view.exchange || null, label: view.title } }}
                range={p.range} timeframe={p.timeframe} historyStart={p.historyStart} times={d.times} nowMs={p.nowMs} staleSeconds={p.staleSeconds}
                marketClosed={p.marketClosed} indOn={p.indOn} groupsOn={p.groupsOn} show={show} timeSync={p.timeSync} levels={p.peerLevels || {}}
                words={p.pair ? { contract: p.pair.source === 'idea' ? 'suggested option' : p.pair.source === 'trade' ? 'your trade' : undefined } : {}}
                panes={{ [p.pair ? p.pair.main : 'single']: { node: p.chartSlot, closed: d.closed, lines: shownLines, liveTime: p.liveCandleTime,
                  title: p.pair ? (p.pair.main === 'contract' ? view.title : undefined) : '', onAligned: p.onAligned } }} />}
            </div>
          </div>
          <div className={styles.below} data-testid="live-chart-below">
            <div className={styles.readoutRow}>
              <p className={styles.readout} aria-live="polite" data-testid="live-chart-readout" title={KEYS_HINT}>{p.readout || 'Click the chart, then ← → steps one candle.'}</p>
              <p className={styles.legend} data-testid="live-chart-legend" title={`${view.chartSymbol} · ${timeframeLabel(p.timeframe)} · ${d.legend}`}>
                <span className={styles.num}>{view.chartSymbol} · {timeframeLabel(p.timeframe)} · {d.legend}</span> <Why label="forming candle" text={why.forming} />
                {d.weekly && <> · <span>indicators on 1D only</span> <Why label="1W built from daily" text={why.weekly} /></>}
              </p>
              <button type="button" className={`${styles.btn} ${styles.inlineBtn}`} aria-expanded={p.showTable} onClick={p.onToggleTable}>Levels and last 20 candles</button>
              {/* T-1051 (owner 18 Oct: notes under the chart cut off in a tiny scroll strip): the long reference text folds into
                  one line, so everything under the chart shows in full and the chart keeps its height */}
              <details className={styles.about} data-testid="live-chart-about">
                <summary>About · not a signal</summary>
                <TimeframeWhy range={p.range} />
                <p className={styles.disclaimer} data-testid="live-chart-disclaimer">
                  Research and monitoring only; not a buy or sell signal. Kite candles via the MarketMind server (forming candle from
                  WebSocket ticks); indicators and levels use closed candles; all lines are read-only. Your trades: Trade Tracker fills, first in first out; P&amp;L before charges.
                </p>
              </details>
            </div>
            {d.underlyingNote && <div className={styles.banner} data-kind="frozen" role="status">{d.underlyingNote} <Why label="frozen zone" text={why.frozen} /></div>}
            {p.note && <div className={styles.banner} data-kind="info" role="status">{p.note}</div>}
            {d.closedNote && <div className={styles.banner} data-kind="info" role="status">{d.closedNote}</div>}
            {z && (
              <p className={styles.freeze} data-testid="live-chart-freeze">
                <span className={styles.hatch} aria-hidden="true" />
                {z.endsAtNow ? `FROZEN ${z.startText}–now (closing auction${view.freezeKind === 'cas' ? ', CM_CAS stock' : ', index'}): candles from ${z.startText} are hatched, not closed prices`
                  : `official close ${z.endText} · last continuous ${z.startText} (candles ${z.startText}–${z.endText} hatched: closing auction${view.freezeKind === 'cas' ? ', CM_CAS stock' : ', index'})`}
                {' '}<Why label="frozen zone" text={why.frozen} />
              </p>
            )}
            {p.showTable && <CandleTable closed={d.closed} lines={shownLines} timeframe={p.timeframe} indexSeries={d.indexSeries} />}
          </div>
        </section>
        <aside className={`${styles.context} ${styles.side}`} aria-label="Context" data-side="context" data-folded={sideOpen ? undefined : 'true'}>
          {/* T-2118: on a phone the context folds under the chart (the button shows only there; wider screens show the cards) */}
          <button type="button" className={styles.sideFold} aria-expanded={sideOpen} onClick={() => setSideOpen(v => !v)}>Session, levels and symbol notes</button>
          <SessionCard facts={sessionFacts(d.closed, d.indexSeries, p.timeframe)} indexSeries={d.indexSeries} />
          <LevelsCard trendReason={d.trend?.reason || ''} groupsOn={p.groupsOn} show={show} onFocusLevel={p.onFocusLevel} lines={shownLines} mineNotes={d.mineNotes} hasTrade={!!view.trade} why={why} />
          <OnSymbolCard view={view} fills={d.fills} fillsAsOfText={d.fillsAsOf} symbolIdeas={p.symbolIdeas || []}
            lastPrice={d.lastPrice} nowMs={p.nowMs} />
          <OptionAlertDisclosure />
        </aside>
      </div>
    </div>
    </DrawerProvider>
    </div>
  );
}

export { istHM };
