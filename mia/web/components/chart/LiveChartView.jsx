import {DrawerProvider, KpiStrip} from '@/components/ui';
import {chartKpis} from './chart-kpis';
// T-398 Live chart: the presentational layer (no effects, no network), so the server renderer and the tests can
// render every state. The chart canvas itself is passed in as `chartSlot` by LiveChart.
import { useState } from 'react';
import styles from './LiveChart.module.css';
import { RANGES, LEVEL_GROUPS } from '@/lib/chart-history';
import { CHART_INDICATORS as INDICATORS } from './catalogue';
import { hmText } from '@/components/dashboard/schedule';
import IdeaComparisonPanel from './IdeaComparisonPanel';
import {
  contractLabel, fmtPrice, fmtQty, istHM, istHMS, lastCandlesRows, readoutText, timeframeButtons, timeframeLabel, TIMEFRAME_FOOTNOTE, MINE_STYLES, INTERVAL_SECONDS,
} from './model';
import { whyTexts } from './teaching';
import { plain } from '@/lib/plain-words';
import { SHOW_DEFAULT, SHOW_GROUPS } from './display';

// T-1020: the keyboard / mouse hint is the readout's tooltip (it took a full line under the chart)
const KEYS_HINT = "Wheel scrolls the page · Ctrl + wheel zooms · click to focus, Esc releases · drag right for older candles · touch: two fingers pan, long-press shows the crosshair";

const LINE_STYLE_CSS = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];
const PANE_IDS = ['rsi14', 'atr14', 'adx14'];
const AGE_TONE = { LIVE: 'ok', DELAYED: 'action', STALE: 'action', FROZEN: 'action', CLOSED: 'info', UNAVAILABLE: 'critical' };

export function Why({ text, label }) {
  const [open, setOpen] = useState(false);
  return (
    <span className={styles.whyWrap}>
      <button type="button" className={styles.why} aria-expanded={open} aria-label={`why? ${label}`} title={`Why: ${label}`} onClick={() => setOpen(o => !o)}>ⓘ</button>
      {open && <span className={styles.whyText} role="note">{text}</span>}
    </span>
  );
}

function Rail({ sections, ideasError, selectedKey, onSelect, stockValue, onStockChange, onStockSubmit, stockRef }) {
  const [heldSections, setHeldSections] = useState(null);
  const release = event => { if (!event.currentTarget.contains(document.activeElement)) setHeldSections(null); };
  const items = rows => <ul className={styles.railList}>
    {rows.map(it => (
      <li key={it.key}>
        <button type="button" className={styles.railItem} aria-current={selectedKey === it.key ? 'true' : undefined} onClick={() => onSelect(it)}>
          <span className={styles.railLabel}>{it.label}</span>
          {it.timeText && <small className={styles.ideaTime} data-testid="live-chart-idea-time">{it.timeText}</small>}
          {it.sub && <small className={styles.dim} title={plain(it.sub).title}>{plain(it.sub).text}</small>}
          {it.pnl && <small className={`${styles.num} ${styles.dim}`}>{it.pnl}</small>}
        </button>
      </li>
    ))}
  </ul>;
  return (
    <nav className={`${styles.rail} ${styles.side}`} aria-label="Symbols" data-side="rail"
      onPointerEnter={() => setHeldSections(current => current || sections)} onPointerLeave={release}
      onFocusCapture={() => setHeldSections(current => current || sections)}
      onBlurCapture={event => { if (!event.currentTarget.contains(event.relatedTarget)) setHeldSections(null); }}>
      {(heldSections || sections).map(sec => (
        <details key={sec.id} className={styles.railSection} data-rail={sec.id} open={sec.id === 'indices'}>
          <summary className={styles.railHead}>{sec.title}<span className={styles.railCount}>{sec.items.length}</span></summary>
          {sec.items.length === 0 && <p className={styles.dim}>{sec.empty}</p>}
          {sec.id === 'ideas' && ideasError && <p className={styles.dim} role="status" data-testid="live-chart-ideas-error">{ideasError}</p>}
          {sec.groups ? <div className={styles.ideaGroups}>
            {sec.groups.map(group => <details key={group.id} data-idea-group={group.id} open={group.id === 'active'}>
              <summary>{group.title}<span className={styles.railCount}>{group.items.length}</span></summary>
              {group.items.length ? items(group.items) : <p className={styles.dim}>No {group.title.toLowerCase()} ideas.</p>}
            </details>)}
          </div> : items(sec.items)}
        </details>
      ))}
      <form className={styles.stockForm} onSubmit={onStockSubmit} role="search">
        <label htmlFor="live-chart-stock" className={styles.railHead}>Any stock <kbd>Ctrl K</kbd></label>
        <div className={styles.row}>
          <input id="live-chart-stock" ref={stockRef} value={stockValue} maxLength={20} placeholder="e.g. RELIANCE" onChange={onStockChange} autoComplete="off" />
          <button type="submit" className={styles.btn}>Go</button>
        </div>
      </form>
    </nav>
  );
}

function Seg({ label, children }) {
  return <div className={styles.segWrap}><span className={styles.segLabel}>{label}</span><div className={styles.seg} role="group" aria-label={label}>{children}</div></div>;
}

// T-1142 (owner 20 Oct: "dropdown for time frame instead of utilizing full space on top and also move indicators and
// other tools to top of the chart"): one compact row. Range and timeframe are selects (a timeframe the range does not
// offer stays listed, disabled, with its reason as the option's title); indicators and level groups open as menus.
function ToolMenu({ label, testId, children, count }) {
  return (
    <details className={`${styles.overlayMenu} ${styles.toolMenu}`} data-testid={testId}>
      <summary>{label}{count ? <span className={styles.menuCount}> {count}</span> : null}</summary>
      <div className={styles.toolPanel}>{children}</div>
    </details>
  );
}

function Toolbar({ view, d, liveStatus, basis, onBasis, range, onRange, timeframe, onTimeframe, loading, onRefresh, show = SHOW_DEFAULT, onToggleShow,
  indOn, onToggleInd, onAllOff, groupsOn, onToggleGroup, why }) {
  const tfs = timeframeButtons(range);
  const indCount = indOn ? INDICATORS.filter(i => indOn[i.id]).length : 0;
  const groupCount = groupsOn ? LEVEL_GROUPS.filter(g => g.id !== 'idea' && groupsOn[g.id]).length : 0;
  return (
    <div className={styles.toolbar} data-testid="live-chart-toolbar">
      <h2 className={styles.symbol}>{view.title}</h2>
      <label className={styles.segWrap}><span className={styles.segLabel}>Range</span>
        <select className={styles.select} aria-label="Range" value={range} onChange={e => onRange(e.target.value)} data-testid="live-chart-range">
          {RANGES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
        </select></label>
      <label className={styles.segWrap}><span className={styles.segLabel}>Timeframe</span>
        <select className={styles.select} aria-label="Timeframe" value={timeframe} onChange={e => onTimeframe(e.target.value)} data-testid="live-chart-timeframe">
          {tfs.map(t => <option key={t.id} value={t.id} disabled={!t.ok} title={t.ok ? t.label : t.reason}>{t.label.split(' (')[0]}{t.ok ? '' : ' ✕'}</option>)}
        </select></label>
      {onToggleInd && (
        <ToolMenu label="Indicators" testId="live-chart-indicators-menu" count={indCount}>
          {d ? <IndicatorsCard indOn={indOn} onToggle={onToggleInd} onAllOff={onAllOff} rules={d.rules} why={why} indexSeries={d.indexSeries} />
            : <p className={styles.menuNote}>Indicators appear when the chart data has loaded.</p>}
        </ToolMenu>
      )}
      {onToggleGroup && (
        <ToolMenu label="Levels" testId="live-chart-levels-menu" count={groupCount}>
          <LevelGroups groupsOn={groupsOn} onToggle={onToggleGroup} why={why} />
        </ToolMenu>
      )}
      {/* T-1142: what is drawn (levels, indicators, labels, session markers, my trades, ideas) is one Show menu, so every
          control fits one toolbar row; the menu's count says how many groups are hidden */}
      {onToggleShow && (
        <details className={styles.overlayMenu} data-testid="live-chart-overlay-menu">
          <summary>Show{(() => { const off = [...SHOW_GROUPS.map(g => g.id), 'mine', 'ideas'].filter(id => !show[id]).length; return off ? <span className={styles.menuCount}> {off} off</span> : null; })()}</summary>
          <div role="group" aria-label="Show on the chart">
            {SHOW_GROUPS.map(g => <button key={g.id} type="button" data-show={g.id} title={g.title} aria-pressed={!!show[g.id]} onClick={() => onToggleShow(g.id)}>{g.label}</button>)}
            <button type="button" data-show="mine" aria-pressed={!!show.mine} onClick={() => onToggleShow('mine')}>My trades</button>
            <button type="button" data-show="ideas" aria-pressed={!!show.ideas} onClick={() => onToggleShow('ideas')}>Ideas</button>
          </div>
        </details>
      )}
      {/* 22 Oct night: the late-arriving status (price pill, option Price switch) sits AFTER the fixed controls, so Range,
          Timeframe, Indicators, Levels and Show never move under the pointer while data loads (Show jumped 764 -> 1051 px
          and an early click hit another control: root cause of the T-1147 gate flake) */}
      {d ? <span className={styles.pill} data-tone={AGE_TONE[d.age.tone]} data-age={d.age.tone} data-stream-status={liveStatus || 'CONNECTING'} data-testid="live-chart-last-price" title={d.age.title}>
        Last {d.lastPrice === null ? '—' : fmtPrice(d.lastPrice)} · {d.age.text}</span>
        : <span className={styles.pill} data-age="loading" data-testid="live-chart-last-price" title="Loading the chart data">Last — · loading</span>}
      {view.option && (
        <Seg label="Price">
          <button type="button" aria-pressed={basis === 'premium'} onClick={() => onBasis('premium')}>Premium</button>
          <button type="button" aria-pressed={basis === 'underlying'} onClick={() => onBasis('underlying')}>Underlying</button>
        </Seg>
      )}
      <span className={styles.grow} />
      <button type="button" className={`${styles.btn} ${styles.refreshBtn}`} onClick={onRefresh} aria-busy={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
    </div>
  );
}

// T-610: the timeframe reasons are prose, so they sit under the chart (aria-describedby still points at them).
function TimeframeWhy({ range }) {
  const off = timeframeButtons(range).filter(t => !t.ok);
  return (
    <div className={styles.tfWhy} data-testid="live-chart-tf-why">
      {off.map(t => <span key={t.id} id={`tf-why-${t.id}`} data-tf-reason={t.id}>{t.reason}</span>)}
      <span>{TIMEFRAME_FOOTNOTE}</span>
    </div>
  );
}

function IndicatorsCard({ indOn, onToggle, onAllOff, rules, why, indexSeries }) {
  const reasonFor = id => indexSeries && (id === 'volume' || id === 'vwap')
    ? {ok: false, reason: 'indices have no traded volume'}
    : (id === 'volume' ? rules.volume : id === 'vwap' ? (rules.vwap.ok ? rules.other : rules.vwap) : rules.other);
  const whyKey = id => (id.startsWith('ema') ? 'ema' : id);
  const reasons = indexSeries ? [] : [...new Set(INDICATORS.map(i => reasonFor(i.id)).filter(r => !r.ok).map(r => r.reason))];
  return (
    <section className={styles.card} aria-labelledby="live-chart-ind">
      <h2 id="live-chart-ind" className={styles.cardHead}>Indicators <span className={styles.dim}>closed candles only</span></h2>
      <ul className={styles.toggles}>
        {INDICATORS.map(i => {
          const r = reasonFor(i.id);
          return (
            <li key={i.id}>
              <button type="button" className={styles.chip} aria-pressed={!!indOn[i.id] && r.ok} aria-disabled={r.ok ? undefined : 'true'}
                data-off={r.ok ? undefined : 'true'} data-ind={i.id}
                title={indexSeries && (i.id === 'volume' || i.id === 'vwap') ? 'indices have no traded volume' : undefined}
                onClick={() => { if (r.ok) onToggle(i.id); }}>
                <i className={styles.swatch} style={{ borderTopColor: i.color }} />{i.label}{r.ok ? '' : ' (unavailable)'}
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
  const groups = LEVEL_GROUPS.filter(g => g.id !== 'idea');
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
              <span className={styles.num}>{l.title}</span><span className={styles.levelPrice}>{fmtPrice(l.price)}</span>
            </button>
          </li>
        ))}
      </ul>
      {hasTrade && show?.mine && mineNotes.map(n => <p key={n} className={styles.reason} data-mine-note>{n}</p>)}
      {hasTrade && <p className={styles.dim}>My trade lines are drawn {styleWord(MINE_STYLES.avg)} white and red/green, never amber like PDH/PDL. <Why label="open average and first entry" text={why.average} /></p>}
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

function OnSymbolCard({ view, fills, fillsAsOfText, symbolIdeas, lastPrice }) {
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
            {t.status === 'OPEN' && t.price && Number.isFinite(Number(t.price.ltp)) ? <div data-testid="live-chart-position-price"><dt>Price</dt><dd>{fmtPrice(t.price.ltp)} <small>{t.price.label || 'source n/a'}{Number.isFinite(Number(t.price.age_seconds)) ? ` · ${Math.round(Number(t.price.age_seconds))} s old` : ''}</small></dd></div> : null}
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
          <p><a href="/personal-trades">Open in Personal trades</a></p>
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
      {lastPrice !== null && <p className={styles.dim}>Last print {fmtPrice(lastPrice)} ({view.basis === 'underlying' || view.basis === 'spot' ? 'spot' : view.basis}).</p>}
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
 * Props: d (deriveChart output), view, sections, selectedKey, range, timeframe, basis, indOn, groupsOn, loading, note,
 * readout, showTable, symbolIdeas, chartSlot, ariaLabel and the handlers.
 */
export function LiveChartView(p) {
  const { d, view } = p;
  const why = whyTexts({ freezeStart: hmText(p.d.times?.indexFrozen?.[0] ?? p.d.times?.auction?.[0]), freezeEnd: hmText(p.d.times?.indexFrozen?.[1] ?? p.d.times?.auction?.[1]), foClose: hmText(p.d.times?.foCont?.[1]) });
  const z = d.zones.at(-1);
  const show = p.show || SHOW_DEFAULT;
  const shownLines = p.shownLines || d.lines;   // T-521: the lists name only the lines the "Show:" toggles leave on the chart
  const panes = show.indicators ? PANE_IDS.filter(id => p.indOn[id] && d.rules.other.ok).length : 0;
  // T-1403 P8 (T-1394 3.2, 6.5): the one template's KPI strip over the chart workspace; the KPIs open the one drawer
  const kpis = chartKpis({ d, view, staleSeconds: p.staleSeconds, loading: p.loading });
  return (
    <div className={`ui-page ${styles.page}`} data-ui-page="Charts" data-kpis="yes">
    <DrawerProvider>
    {/* the page name sits outside the chart's scroll box (t617: a hidden heading must not escape its scroller) */}
    <h1 className="ui-sr">Charts</h1>
    <KpiStrip kpis={kpis} label="Charts: key figures" />
    <div className={styles.root} data-testid="chart">
      {/* T-1141: session, Kite and read-only state live once in the app shell; T-1142: one compact toolbar row */}
      <Toolbar view={view} d={d} liveStatus={p.liveStatus} basis={p.basis} onBasis={p.onBasis} range={p.range} onRange={p.onRange} timeframe={p.timeframe}
        onTimeframe={p.onTimeframe} loading={p.loading} onRefresh={p.onRefresh} show={show} onToggleShow={p.onToggleShow}
        indOn={p.indOn} onToggleInd={p.onToggleInd} onAllOff={p.onAllOff} groupsOn={p.groupsOn} onToggleGroup={p.onToggleGroup} why={why} />
      <div className={styles.grid}>
        <Rail sections={p.sections} ideasError={p.ideasError} selectedKey={p.selectedKey} onSelect={p.onSelect} stockValue={p.stockValue}
          onStockChange={p.onStockChange} onStockSubmit={p.onStockSubmit} stockRef={p.stockRef} />
        <section className={styles.main} aria-label="Chart">
          {/* T-610/T-641: controls live in one full-width row above the grid; only an honest empty state may precede
              the chart. Every other note sits below the chart. */}
          <div className={styles.stage} data-testid="live-chart-stage">
            {d.empty && <div className={`${styles.banner} ${styles.slim} ${styles.emptyOverlay}`} data-kind={d.empty.kind} data-testid="live-chart-empty" role={d.empty.kind === 'kite' || d.empty.kind === 'error' ? 'alert' : 'status'}>
              {d.empty.text}{d.empty.retry && <> <button type="button" className={styles.btn} onClick={p.onRefresh} disabled={p.loading}>Retry</button></>}{d.empty.reconnect && <> <a href="/system">Open System</a></>}
            </div>}
            <div className={`${styles.frame} ${p.comparisonPair || p.tradePair ? styles.pairedFrame : ''}`} data-panes={panes} data-focused-level={p.focusedLevel || undefined} data-live-candle={p.liveCandleTime || undefined} data-trend={p.trendState || undefined}
              data-session-divider={p.sessionDividerDate || undefined} data-ema20-points={p.d.indicators.ema20?.filter(value => value !== null).length || 0} data-testid="live-chart-frame">
              <div className={styles.chartPair} data-testid={p.comparisonPair ? 'live-chart-pair' : p.tradePair ? 'live-chart-trade-pair' : undefined} data-paired={p.comparisonPair || p.tradePair ? 'true' : 'false'}>
                <section className={styles.chartPane} aria-label={p.comparisonPair ? 'Underlying chart' : p.tradePair ? 'Option premium chart' : 'Price chart'} data-testid={p.comparisonPair ? 'live-chart-underlying-pane' : p.tradePair ? 'live-chart-trade-premium-pane' : undefined}
                  data-range={p.range} data-timeframe={p.timeframe} data-candle-count={p.d.closed.length}
                  data-first-candle={p.d.closed[0]?.time ?? undefined} data-last-candle={p.d.closed.at(-1)?.time ?? undefined}>
                  {p.comparisonPair && <h2>{p.comparisonPair.underlying.label} · underlying</h2>}
                  {p.tradePair && <h2>{view?.title || 'Your trade'} · premium (your levels)</h2>}
                  {p.chartSlot}
                </section>
                {p.comparisonPair && <IdeaComparisonPanel idea={p.comparisonIdea} identity={p.comparisonPair.option} indOn={p.indOn} groupsOn={p.groupsOn} show={show} range={p.range} timeframe={p.timeframe} timeSync={p.timeSync} historyStart={p.historyStart} staleSeconds={p.staleSeconds} />}
                {p.tradePair && <IdeaComparisonPanel idea={null} identity={p.tradePair.underlying} role="underlying" indOn={p.indOn} groupsOn={p.groupsOn} show={show} range={p.range} timeframe={p.timeframe} timeSync={p.timeSync} historyStart={p.historyStart} staleSeconds={p.staleSeconds} />}
              </div>
            </div>
            {p.comparisonIdea && !p.comparisonPair && <div className={styles.banner} role="status">The option contract is missing from this idea, so its chart cannot be selected safely.</div>}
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
        <aside className={`${styles.context} ${styles.side}`} aria-label="Context" data-side="context">
          <SessionCard facts={sessionFacts(d.closed, d.indexSeries, p.timeframe)} indexSeries={d.indexSeries} />
          <LevelsCard trendReason={d.trend?.reason || ''} groupsOn={p.groupsOn} show={show} onFocusLevel={p.onFocusLevel} lines={shownLines} mineNotes={d.mineNotes} hasTrade={!!view.trade} why={why} />
          <OnSymbolCard view={view} fills={d.fills} fillsAsOfText={d.fillsAsOf} symbolIdeas={p.symbolIdeas || []}
            lastPrice={d.lastPrice} />
        </aside>
      </div>
    </div>
    </DrawerProvider>
    </div>
  );
}

export { istHM };
