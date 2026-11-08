import {fixed, signedNumber} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import {DrawerProvider, KpiStrip, Loading} from '@/components/ui';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {SideNav, sideActive} from '@/components/ui/SideNav';   // Part 9: the one left menu
import SideSection from '@/components/ui/SideSection';
import {chartKpis} from './chart-kpis';
import { candleSession } from '@/lib/market-day';
// T-398 Live chart: the presentational layer (no effects, no network), so the server renderer and the tests can
// render every state. The chart canvas itself is passed in as `chartSlot` by LiveChart.
import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import styles from './LiveChart.module.css';
import { RANGES, TIMEFRAMES, ideaContractWords, indicatorColor, rangeForTimeframe } from '@/lib/chart-history';
import { CHART_INDICATORS as INDICATORS } from './catalogue';
import { hmText } from '@/lib/market-calendar';
import PairedChart from './PairedChart';
import {
  contractLabel, fmtQty, istHM, lastCandlesRows, readoutText, timeframeButtons, timeframeLabel, TIMEFRAME_FOOTNOTE, MINE_STYLES, INTERVAL_SECONDS,
} from './model';
import { whyTexts } from './teaching';
import { plain } from '@/lib/plain-words';
import { positionPriceStatus } from '../personal/live-prices';
import { SHOW_DEFAULT } from './display';
import { learnNotes, toolbarButtons, trendReasonFor } from './toolbar-model';
import {stockChoices, stockResultsView} from './stock-search';
import {LAYOUT} from '@/lib/ui-layout.js';
import {ageLabel} from '@/lib/ist-format';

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
      <button type="button" className={styles.why} aria-expanded={open} aria-label={`why? ${label}`} title={`Why: ${label}`} onClick={() => setOpen(o => !o)}><span aria-hidden="true">ⓘ</span></button>
      {open && <span className={styles.whyText} role="note">{text}</span>}
    </span>
  );
}

// T-1510: the rail is the Desk's own list (same lanes, rows and order as the Desk; footer lanes folded). T-2340 (owner 29
// Oct): the indices and the search moved to the pick bar above the charts; the rail is My trades, your manual watch list
// and the rest of the Desk list.
// T-2547: when an empty rail lane fills (the manual watch list's own words already say how)
const RAIL_FILLS = Object.freeze({active: 'Your open trades show here as Kite reports them.',
  decide: 'An idea shows here when the Desk raises one.', watch: 'An idea shows here when the Desk raises one.',
  done: 'An idea shows here once it ends or is decided.'});

function Rail({ sections, listError, listLoading = false, selectedKey, onSelect, onOpenSection, historyNote = '', currentWatchItem, manualWatchMessage, onAddCurrentToWatch, onRemoveFromWatch }) {
  const [heldSections, setHeldSections] = useState(null);
  const shown = heldSections || sections;
  // the list is held still under the pointer, except for the answer the trader asked for by opening a waiting lane
  useEffect(() => { setHeldSections(held => {
    if (!held) return null;
    if (held.some(s => s.pending) && !sections.some(s => s.pending)) return sections;
    const liveWatch = sections.find(s => s.id === 'manual-watch');
    const currentWatch = held.find(s => s.id === 'manual-watch');
    return liveWatch && currentWatch?.items !== liveWatch.items
      ? held.map(s => s.id === 'manual-watch' ? liveWatch : s) : held;
  }); }, [sections]);
  // Part 9: each lane is a section of the one left menu (components/ui/SideNav SideHead): open as the model says until the
  // viewer folds or opens it here; opening one asks for its read (onOpenSection, the Finished lane)
  const [opened, setOpened] = useState({});
  const isOpen = sec => (opened[sec.id] ?? Boolean(sec.open));
  const toggle = sec => () => {
    const next = !isOpen(sec);
    setOpened(o => ({...o, [sec.id]: next}));
    if (next) onOpenSection?.(sec);
  };
  // T-2196: a Desk lane drawn above the watch list (My trades) says it is reading until the Desk list answers, never "No open trades."
  // T-1698: a lane whose read waits for it to be opened (Finished) shows no final count until then
  const section = sec => {
    const open = isOpen(sec);
    const reading = sec.lane && listLoading;
    // T-3266: the one left-menu section (components/ui/SideSection), shared with the Desk and Trades
    return <SideSection key={sec.id} as="section" className={styles.railSection} data-rail={sec.id} data-open={open ? 'true' : undefined} data-pending={!reading && sec.pending ? 'true' : undefined}
      title={sec.title} open={open} onToggle={toggle(sec)} headTestid="rail-head" foldCount={null}
      count={reading ? null : <span title={sec.pending ? 'Open to read today\'s decided entries' : undefined}>{sec.pending ? `${sec.items.length}+` : sec.items.length}</span>}>
      {reading ? <p className={styles.dim} role="status">Reading your trades…</p> : <>
        {/* T-3235: a list section names its source and session (RESEARCH · For Mon 9 Nov, from Fri 6 Nov's close) */}
        {sec.note ? <p className={styles.dim} data-rail-note="">{sec.note}</p> : null}
        {sec.pending && historyNote && <p className={styles.dim} role="status" data-testid="live-chart-history-note">{historyNote}</p>}
        {sec.items.length === 0 && !sec.pending && <EmptyState title={sec.empty} reason={RAIL_FILLS[sec.lane] || undefined} today={Boolean(sec.lane)} />}
        {items(sec.items)}
      </>}
    </SideSection>;
  };
  // T-2196: everything up to the manual watch list (My trades first: railModel) is drawn from the first paint, the rest
  // of the Desk list once its read answered
  const watchAt = shown.findIndex(s => s.id === 'manual-watch');
  const cut = (watchAt >= 0 ? watchAt : shown.findIndex(s => s.id === 'desk-active')) + 1;
  const head = shown.slice(0, cut), tail = shown.slice(cut);
  const release = event => { if (!event.currentTarget.contains(document.activeElement)) setHeldSections(null); };
  const items = rows => <ul className={styles.railList}>
    {rows.map(it => (
      <li key={it.key} data-desk-key={it.deskKey || undefined}>
        <button type="button" className={`ui-side-item ${styles.railItem}`} {...sideActive(selectedKey === it.key)} onClick={() => onSelect(it)}>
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
    <SideNav label="Symbols" className={`${styles.rail} ${styles.side}`} data-side="rail"
      onPointerEnter={() => setHeldSections(current => current || sections)} onPointerLeave={release}
      onFocusCapture={() => setHeldSections(current => current || sections)}
      onBlurCapture={event => { if (!event.currentTarget.contains(event.relatedTarget)) setHeldSections(null); }}>
      {head.map(section)}
      <div className={styles.watchTools} data-testid="manual-watch-tools">
        {/* drawn from the first paint (disabled until a chart is chosen) so its arrival never moves the rail (T-1648) */}
        <button type="button" className={styles.btn} onClick={onAddCurrentToWatch} disabled={!currentWatchItem}>Add current chart to manual watch</button>
        <span className={styles.dim}>Saved on this browser · watch only; never approval.</span>
        {manualWatchMessage ? <span className={styles.dim} role="status">{manualWatchMessage}</span> : null}
      </div>
      {listError && <div data-testid="live-chart-list-error"><ErrorState what={listError.what} message={listError.message} lastGood={listError.at}
        onRetry={listError.retry} detail={listError.detail} /></div>}
      {listLoading ? <p className={styles.dim} role="status" data-testid="live-chart-list-loading">Loading the Desk list…</p> : tail.map(section)}
    </SideNav>
  );
}

// T-2340 (owner 29 Oct: "move the indices selection & search stocks on top of the charts"): ONE bar above the charts with
// the index buttons and the stock / option search (Ctrl K). The matches float under the search while it holds text.
function PickBar({ indices = [], selectedKey, onSelect, stockValue = '', onStockChange, onStockSubmit, onStockClear, stockRef, stockChoices: availableStocks = [],
  stockListLoading = false, stockListError = null, onStockPick = () => {} }) {
  const query = String(stockValue || '');
  const stockResults = useMemo(() => stockChoices({items: availableStocks}, query), [availableStocks, query]);
  // T-2170: a short list (layout.json chartSearch.shown) plus "Show more" (chartSearch.step); a new search starts short again
  const {shown: firstShown, step: moreStep} = LAYOUT.chartSearch;
  const [more, setMore] = useState({query: '', shown: firstShown});
  const shownCount = more.query === query ? more.shown : firstShown;
  const stockView = stockResultsView(stockResults, shownCount, moreStep);
  const open = query.trim() !== '';
  return (
    <div className={styles.pickBar} data-testid="chart-pick-bar">
      <div className={styles.indexPick} role="group" aria-label="Indices" data-rail="indices">
        {indices.map(it => <button key={it.key} type="button" className={styles.pickBtn} aria-pressed={selectedKey === it.key} onClick={() => onSelect(it)}>{it.label}</button>)}
      </div>
      <form className={styles.stockForm} onSubmit={onStockSubmit} role="search" onKeyDown={e => { if (e.key === 'Escape' && open) { e.preventDefault(); onStockClear?.(); } }}>
        <label htmlFor="live-chart-stock" className="ui-sr">Search stocks or options</label>
        <div className={styles.row}>
          <input id="live-chart-stock" type="search" aria-label="Search stocks or options" ref={stockRef} value={query} maxLength={30} placeholder="Stock or option symbol (Ctrl K)" onChange={onStockChange} autoComplete="off"
            aria-controls="chart-stock-results" aria-expanded={open} />
          <button type="submit" className={styles.btn}>Go</button>
        </div>
        {open ? <div className={styles.stockResults} id="chart-stock-results" data-testid="chart-stock-results">
          {stockListLoading ? <p className={styles.dim} role="status">Loading stocks…</p>
            : stockListError ? <ErrorState what={stockListError.what} lastGood={stockListError.at} onRetry={stockListError.retry} detail={stockListError.detail} />
              : stockResults.length ? <><ul className={styles.stockList} aria-label="Available stocks">{stockView.visible.map(item => <li key={item.symbol}>
                <button type="button" className={styles.stockChoice} onClick={() => onStockPick(item.symbol)}><strong>{item.symbol}</strong>{item.companyName ? <small>{item.companyName}</small> : null}</button>
              </li>)}</ul>
                {stockView.hidden > 0 ? <p className={styles.stockMore} data-testid="chart-stock-more">
                  <button type="button" className={styles.stockMoreBtn} onClick={() => setMore({query, shown: shownCount + moreStep})}>Show {stockView.next} more</button>
                  <span className={styles.dim}>{stockView.hidden} more · type to narrow</span>
                </p> : null}</>
                : <p className={styles.dim} role="status">No stocks match. Go opens the symbol as typed (an option opens with its underlying).</p>}
        </div> : null}
      </form>
    </div>
  );
}

// T-1142 / T-1510 / T-2340: the one toolbar: timeframe, range, refresh and the last price on the first row, then every
// line, pane and level as its own on / off switch (toolbar-model.js). T-2507 (design 8.2): the switches sit in three menus
// (Lines, Indicators, Options lines), each naming how many are on; nothing is offered twice. The chart titles are the
// panes' own headings (PairedChart), never cut here.
function Toolbar({ pick = null, d, liveStatus, range, onRange, timeframe, onTimeframe, loading, onRefresh, buttons = [], onToggle }) {
  const reasons = d && !d.indexSeries ? [...new Set(buttons.flatMap(g => g.items).filter(b => b.on && b.reason).map(b => b.reason))] : [];
  return (
    <div className={styles.toolbar} data-testid="live-chart-toolbar">
      <div className={styles.toolRow}>
        {pick}
        <label className={styles.segWrap}><span className={styles.segLabel}>Timeframe</span>
          <select className={styles.select} aria-label="Timeframe" value={timeframe} onChange={e => onTimeframe(e.target.value)} data-testid="live-chart-timeframe">
            {TIMEFRAMES.map(t => <option key={t.id} value={t.id}>{timeframeLabel(t.id).split(' (')[0]}</option>)}
          </select></label>
        <label className={styles.segWrap}><span className={styles.segLabel}>Range</span>
          <select className={styles.select} aria-label="Range" value={range} onChange={e => onRange(e.target.value)} data-testid="live-chart-range">
            {RANGES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
          </select></label>
        <button type="button" className={`${styles.btn} ${styles.refreshBtn}`} onClick={onRefresh} aria-busy={loading} data-testid="live-chart-refresh">{loading ? 'Loading…' : 'Refresh'}</button>
        {/* 22 Oct night: the late-arriving price pill sits AFTER the fixed controls, so nothing moves under the pointer while
            data loads (root cause of the T-1147 gate flake) */}
        {d ? <span className={styles.pill} data-tone={AGE_TONE[d.age.tone]} data-age={d.age.tone} data-stream-status={liveStatus || 'CONNECTING'} data-testid="live-chart-last-price" title={[`Last ${d.lastPrice === null ? "—" : fixed(d.lastPrice)} · ${d.age.text}`, d.age.title].filter(Boolean).join(" · ")}>
          Last {d.lastPrice === null ? '—' : fixed(d.lastPrice)} · {d.age.text}</span>
          : <span className={styles.pill} data-age="loading" data-testid="live-chart-last-price" title="Loading the chart data">Last — · loading</span>}
      </div>
      <div className={styles.toggleBar} role="group" aria-label="On the chart" data-testid="live-chart-toggles">
        {buttons.map(g => (
          <details key={g.id} className={styles.toggleMenu} data-toggle-group={g.id}>
            <summary className={styles.toggleMenuHead}>{g.label}<span className={styles.dim}> · {g.items.filter(b => b.pressed).length} on</span></summary>
            <div className={styles.toggleGroup} role="group" aria-label={g.label}>
            {g.items.map(b => (
              <button key={b.key} type="button" className={styles.toggle} data-toggle={b.key} data-ind={b.kind === 'ind' ? b.id : undefined}
                aria-pressed={b.pressed} aria-disabled={b.reason ? 'true' : undefined} data-on={b.on ? 'true' : 'false'} title={b.title}
                onClick={() => { if (!b.reason) onToggle?.(b); }}>
                {b.kind === 'ind' ? <i aria-hidden="true" className={styles.swatch} style={{ borderTopColor: indicatorColor(INDICATORS.find(i => i.id === b.id)) }} /> : null}{b.label}
              </button>
            ))}
            </div>
          </details>
        ))}
      </div>
      {reasons.map(r => <p key={r} className={styles.reason} data-ind-reason>{r}</p>)}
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

function LevelsCard({ groupsOn, show, onFocusLevel, lines, mineNotes, hasTrade, why, loading = false }) {
  return (
    // T-1394 (t617 axe "scrollable-region-focusable"): in the context column this card scrolls (overflow-y auto) and,
    // with no level drawn, holds no button, so a keyboard user could not scroll it; the card itself takes focus
    <section className={styles.card} aria-labelledby="live-chart-lv" tabIndex={0}>
      <h2 id="live-chart-lv" className={styles.cardHead}>Trade levels <span className={styles.dim}>read-only · switch groups in the Lines menu</span></h2>
      <ul className={styles.levelList} aria-label="Trade levels">
        {lines.map(l => (
          <li key={l.id} data-group={l.group}>
            <button type="button" className={styles.levelButton} data-testid="live-chart-level" aria-label={`Focus chart on ${l.title} at ${fixed(l.price)}`} title={l.source || undefined} onClick={() => onFocusLevel(l)}>
              <i aria-hidden="true" className={styles.swatch} style={{ borderTopColor: l.color, borderTopStyle: LINE_STYLE_CSS[l.lineStyle] || 'solid', borderTopWidth: (l.lineWidth || 1) + 1 }} />
              <span className={styles.levelName}><span className={styles.num}>{l.title}</span>
                {l.source ? <small className={styles.levelSource} data-testid="live-chart-level-source">{l.source}</small> : null}</span>
              <span className={styles.levelPrice}>{fixed(l.price)}</span>
            </button>
          </li>
        ))}
      </ul>
      {lines.length === 0 && loading ? <Loading label="Loading the trade levels" lines={2} /> : null}
      {lines.length === 0 && !loading && <EmptyState title="No levels drawn" reason="No level group is on, or this symbol has no levels yet. Switch a group on in the Lines menu to draw its levels here." />}
      {hasTrade && show?.mine && mineNotes.map(n => <p key={n} className={styles.reason} data-mine-note>{n}</p>)}
      {hasTrade && <p className={styles.dim}>My trade lines are drawn {styleWord(MINE_STYLES.avg)} in the text colour, stops red and targets green; market levels are grey dashes. <Why label="open average and first entry" text={why.average} /></p>}
    </section>
  );
}
// T-2547: an empty chart (no candles: none, weekend, holiday, before the open, unverified day) is the shared empty
// state; its words (what, why, when the next session is) are chart/model.js emptyState's, from the session phase
const EMPTY_KINDS = new Set(['none', 'weekend', 'holiday', 'early', 'unverified']);
const styleWord = s => (s.lineStyle === 0 ? 'solid' : 'dashed');

// T-1142 / T-2507 audit M13 and design 8.2: the chart's high and low from closed candles (lib/market-day.js candleSession;
// never a signal). Volume is the KPI's; the index's whole-day range is the Dashboard's.
function HighLowCard({ facts, timeframe, loading = false }) {
  return (
    <section className={styles.card} aria-labelledby="live-chart-sess" data-testid="live-chart-session-facts">
      <h2 id="live-chart-sess" className={styles.cardHead}>Chart high-low <span className={styles.dim}>closed candles · not a signal</span></h2>
      {!facts && loading ? <Loading label="Loading the chart high-low" lines={2} /> : !facts ? <EmptyState title="No closed candles yet" reason="The high and low show once the first candle of this chart closes." today /> : (
        <dl className={`${styles.kv} fit-grid`}>
          <div><dt>High / low</dt><dd className={styles.num}>{fixed(facts.high)} / {fixed(facts.low)}</dd></div>
          <div><dt>Range</dt><dd className={styles.num}>{fixed(facts.range)}</dd></div>
          <div><dt>From open</dt><dd className={styles.num} data-dir={facts.change > 0 ? 'up' : facts.change < 0 ? 'down' : undefined}>
            {signedNumber(facts.change)}{facts.pct === null ? '' : ` (${signedNumber(facts.pct, 2, '%')})`}</dd></div>
          <div><dt>Candles</dt><dd className={styles.num}>{facts.candles} · {istHM(facts.firstTime)}–{istHM(facts.lastTime + (INTERVAL_SECONDS[timeframe] || 0))} IST</dd></div>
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

// T-2507 (design 8.2): the trade file (fills, P&L, its levels and basis) is the Trades page's; here one line and the link
function YourTradeCard({ trade: t, nowMs }) {
  if (!t) return null;
  return (
    <section className={styles.card} aria-labelledby="live-chart-on" data-testid="live-chart-your-trade">
      <h2 id="live-chart-on" className={styles.cardHead}>Your trade on this symbol</h2>
      <p className={styles.strong}>{contractLabel(t)} <span className={styles.dim}>{t.side} {fmtQty(t.quantity)} · {t.status === 'OPEN' ? 'open' : 'closed today'}</span></p>
      {/* T-1327: the one price word of this leg (the Desk and Trades show the same) */}
      {t.status === 'OPEN' && t.price && Number.isFinite(Number(t.price.ltp)) ? <p data-testid="live-chart-position-price">{fixed(t.price.ltp)} <PositionPriceWord trade={t} nowMs={nowMs} /></p> : null}
      <p><a href="/personal-trades">Open in Trades ›</a></p>
    </section>
  );
}

// Owner 6 Nov ("I don't see the current trend line"): what each drawn line is, where it is only a projection and where
// price has gone through it; with no current line, the plain reason. Under the chart, never a signal.
function TrendNote({ trend, on }) {
  const words = [trend?.reason, ...(trend?.notes || [])].filter(Boolean);
  if (!on || !words.length) return null;
  return <p className={styles.reason} data-testid="live-chart-trend-note"><b>Trend lines</b> (dashed; a drawing aid, not a signal). {words.join(' ')}</p>;
}

function PastIdeasCard({ ideas, loading = false }) {
  return (
    <section className={styles.card} aria-labelledby="live-chart-ideas" data-testid="live-chart-ideas">
      <h2 id="live-chart-ideas" className={styles.cardHead}>Past ideas on this symbol</h2>
      {ideas.length ? <ul className={styles.fillList}>
        {ideas.map(i => <li key={i.id ?? i.symbol}>{i.kind === 'OPTION' ? 'Option idea' : 'Stock idea'} · {String(i.status || '').toLowerCase()}{i.underlying_invalidation != null ? ` · stop on the underlying ${fixed(i.underlying_invalidation)}` : ''}{ideaContractWords(i).name ? ` · ${ideaContractWords(i).name}` : ''}</li>)}
      </ul> : loading ? <Loading label="Loading the past ideas" lines={1} /> : <EmptyState title="No idea on this symbol today" reason="An idea shows here when the Desk raises one for this symbol." today />}
      <p><a href="/orchestrator">Open the Desk ›</a></p>
    </section>
  );
}

function CandleTable({ closed, timeframe, indexSeries }) {
  const rows = lastCandlesRows(closed, 20);
  return (
    <div className={styles.tables} data-testid="live-chart-table">
      <table className={styles.table}>
        <caption>Last {rows.length} closed candles ({timeframeLabel(timeframe)}), newest first</caption>
        <thead><tr><th scope="col">Time</th><th scope="col">Open</th><th scope="col">High</th><th scope="col">Low</th><th scope="col">Close</th><th scope="col">Volume</th></tr></thead>
        <tbody>{rows.map(c => (
          <tr key={c.time}><td>{readoutText(c, timeframe, { index: indexSeries }).split(' · ')[0]}</td><td className={styles.num}>{fixed(c.open)}</td><td className={styles.num}>{fixed(c.high)}</td>
            <td className={styles.num}>{fixed(c.low)}</td><td className={styles.num}>{fixed(c.close)}</td><td className={styles.num}>{indexSeries ? 'n/a (index)' : fmtQty(c.volume)}</td></tr>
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
  // T-2340: every switch of the toolbar with its state (toolbar-model.js); T-2320: the option-chain group needs an index chain
  const buttons = toolbarButtons({ indOn: p.indOn, groupsOn: p.groupsOn, show, oiOn: p.oiOn || {} }, { rules: d.rules, indexSeries: d.indexSeries, oiSymbol: p.oiSymbol ?? null,
    trendReason: trendReasonFor(view, p.pair) });
  const notes = learnNotes(buttons, why);
  // T-2507 (design 8.2): the newest closed candle's time and age sit in the chart's corner (was the "Last candle" KPI)
  const session = candleSession(d.closed, {indexSeries: d.indexSeries});
  const candleAge = session && Number.isFinite(p.nowMs) ? ageLabel(p.nowMs / 1000 - (session.lastTime + (INTERVAL_SECONDS[p.timeframe] || 0)), p.nowMs) : '';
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
      {/* T-1141: session, Kite and read-only state live once in the app shell. T-2340: the pick bar (indices + search),
          then the chart controls on the same top row, and every switch on the next: one toolbar above the charts */}
      <Toolbar pick={<PickBar indices={p.indices} selectedKey={p.selectedKey} onSelect={p.onSelect} stockValue={p.stockValue} onStockChange={p.onStockChange}
        onStockSubmit={p.onStockSubmit} onStockClear={p.onStockClear} stockRef={p.stockRef} stockChoices={p.stockChoices} stockListLoading={p.stockListLoading}
        stockListError={p.stockListError} onStockPick={p.onStockPick} />} d={d} liveStatus={p.liveStatus} range={p.range} onRange={p.onRange} timeframe={p.timeframe}
        onTimeframe={p.onTimeframe} loading={p.loading} onRefresh={p.onRefresh} buttons={buttons} onToggle={p.onToggle} />
      <div className={styles.grid}>
        <Rail sections={p.sections} listError={p.listError} listLoading={p.listLoading} selectedKey={p.selectedKey} onSelect={p.onSelect}
          onOpenSection={p.onOpenSection} historyNote={p.historyNote}
          currentWatchItem={p.currentWatchItem} manualWatchMessage={p.manualWatchMessage} onAddCurrentToWatch={p.onAddCurrentToWatch} onRemoveFromWatch={p.onRemoveFromWatch} />
        <section className={styles.main} aria-label="Chart">
          {/* T-610/T-641: controls live in one full-width row above the grid; only an honest empty state may precede
              the chart. Every other note sits below the chart. */}
          <div className={styles.stage} data-testid="live-chart-stage">
            {session ? <span className={styles.candleAge} data-testid="live-chart-candle-age" title="When the newest closed candle of this chart ended">
              last candle {istHM(session.lastTime + (INTERVAL_SECONDS[p.timeframe] || 0))}{candleAge ? ` · ${candleAge} ago` : ''}</span> : null}
            {d.empty && <div className={`${styles.banner} ${styles.slim} ${styles.emptyOverlay}`} data-kind={d.empty.kind} data-testid="live-chart-empty" role={d.empty.kind === 'kite' ? 'alert' : d.empty.kind === 'error' ? undefined : 'status'}>
              {/* T-2564: a failed candle read is the shared error state; Retry re-reads this chart's candles only */}
              {d.empty.kind === 'error' ? <ErrorState what="this chart's candles" message={d.empty.message} lastGood={null} onRetry={p.onRefresh} detail={d.empty.detail} />
                : EMPTY_KINDS.has(d.empty.kind) ? <EmptyState title={d.empty.text} /> : d.empty.text}{d.empty.reconnect && <> <a href="/system">Open System</a></>}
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
                  title: p.pair ? (p.pair.main === 'contract' ? view.title : undefined) : view.title, onAligned: p.onAligned } }} />}
            </div>
          </div>
          <div className={styles.below} data-testid="live-chart-below">
            <div className={styles.readoutRow}>
              <p className={styles.readout} aria-live="polite" data-testid="live-chart-readout" title={KEYS_HINT}>{p.readout || 'Click the chart, then ← → steps one candle.'}</p>
              <p className={styles.legend} data-testid="live-chart-legend" title={`${view.chartSymbol} · ${timeframeLabel(p.timeframe)} · ${d.legend}`}>
                <span className={styles.num}>{view.chartSymbol} · {timeframeLabel(p.timeframe)} · {d.legend}</span> <Why label="forming candle" text={why.forming} />
                {d.weekly && <> · <span>indicators on 1D only</span> <Why label="1W built from daily" text={why.weekly} /></>}
              </p>
              <button type="button" className={`${styles.btn} ${styles.inlineBtn}`} aria-expanded={p.showTable} onClick={p.onToggleTable}>Last 20 candles</button>
              {/* T-1051 (owner 18 Oct: notes under the chart cut off in a tiny scroll strip): the long reference text folds into
                  one line, so everything under the chart shows in full and the chart keeps its height */}
              <details className={styles.about} data-testid="live-chart-about">
                <summary>Help · not a signal</summary>
                {/* T-2340 / T-2507 (design 8.2: Learn -> Help): what every line switched on means */}
                {notes.length ? <div data-testid="live-chart-learn">{notes.map(n => <p key={n.key} className={styles.learn} role="note" data-learn={n.key}><b>{n.label}</b> {n.text}</p>)}</div> : null}
                <TimeframeWhy range={p.range} />
                <p className={styles.disclaimer} data-testid="live-chart-disclaimer">
                  Research and monitoring only; not a buy or sell signal. Kite candles via the MarketMind server (forming candle from
                  WebSocket ticks); indicators and levels use closed candles; all lines are read-only. Your trades: recorded fills, first in first out; P&amp;L before charges.
                </p>
              </details>
            </div>
            <TrendNote trend={d.trend} on={p.groupsOn?.trend !== false} />
            {d.underlyingNote && <div className={styles.banner} data-kind="frozen" role="status">{d.underlyingNote} <Why label="frozen zone" text={why.frozen} /></div>}
            {p.note && <div className={styles.banner} data-kind="info" role="status">{p.note}</div>}
            {/* T-2320: the option chain's OI levels say where they come from, how old they are and that they are untested context */}
            {p.oi?.note ? <div className={styles.banner} data-kind={p.oi.stale ? 'frozen' : 'info'} role="status" data-testid="live-chart-oi-note"
              data-oi-state={p.oi.state} data-oi-stale={p.oi.stale ? 'true' : undefined} data-oi-closed={p.oi.closed ? 'true' : undefined}>{p.oi.note}</div> : null}
            {d.closedNote && <div className={styles.banner} data-kind="info" role="status">{d.closedNote}</div>}
            {z && (
              <p className={styles.freeze} data-testid="live-chart-freeze">
                <span className={styles.hatch} aria-hidden="true" />
                {z.endsAtNow ? `FROZEN ${z.startText}–now (closing auction${view.freezeKind === 'cas' ? ', CM_CAS stock' : ', index'}): candles from ${z.startText} are hatched, not closed prices`
                  : `official close ${z.endText} · last continuous ${z.startText} (candles ${z.startText}–${z.endText} hatched: closing auction${view.freezeKind === 'cas' ? ', CM_CAS stock' : ', index'})`}
                {' '}<Why label="frozen zone" text={why.frozen} />
              </p>
            )}
            {p.showTable && <CandleTable closed={d.closed} timeframe={p.timeframe} indexSeries={d.indexSeries} />}
          </div>
        </section>
        <aside className={`${styles.context} ${styles.side}`} aria-label="Context" data-side="context" data-folded={sideOpen ? undefined : 'true'}>
          {/* T-2118: on a phone the context folds under the chart (the button shows only there; wider screens show the cards) */}
          <button type="button" className={styles.sideFold} aria-expanded={sideOpen} onClick={() => setSideOpen(v => !v)}>Trade levels, high-low and ideas</button>
          {/* T-2507 (design 8.2): watch, then information */}
          {/* T-2563: while the chart's first candles are read (from 1181 px the cards are laid out hidden and appear settled,
              T-1648) the column shows the cards' titles and loading lines over that reserved space; it is removed, not
              moved, when the candles land, so nothing on screen shifts. Below 1181 px the cards themselves say loading */}
          {firstLoad ? <div className={styles.contextLoading} data-testid="live-chart-context-loading" role="status" aria-busy="true">
            {[['Trade levels', 2], ['Chart high-low', 2], ['Past ideas on this symbol', 1]].map(([title, lines]) => (
              <section key={title} className={styles.card} data-loading-card={title}>
                <h2 className={styles.cardHead}>{title}</h2><Loading label={`Loading ${String(title).toLowerCase()}`} lines={lines} />
              </section>))}
          </div> : null}
          <LevelsCard groupsOn={p.groupsOn} show={show} onFocusLevel={p.onFocusLevel} lines={shownLines} mineNotes={d.mineNotes} hasTrade={!!view.trade} why={why}
            loading={firstLoad} />
          <HighLowCard facts={session} timeframe={p.timeframe} loading={firstLoad} />
          <PastIdeasCard ideas={p.symbolIdeas || []} loading={Boolean(p.symbolIdeasLoading)} />
          <YourTradeCard trade={view.trade} nowMs={p.nowMs} />
          <OptionAlertDisclosure />
        </aside>
      </div>
    </div>
    </DrawerProvider>
    </div>
  );
}

export { istHM };
