import PageHeader from '@/components/ui/PageHeader';
// T-398 Live chart v2: the presentational layer (no effects, no network), so the server renderer and the tests can
// render every state. The chart canvas itself is passed in as `chartSlot` by ChartV2.
import { useState } from 'react';
import styles from './ChartV2.module.css';
import { RANGES, LEVEL_GROUPS } from '@/lib/chart-history';
import { V2_INDICATORS as INDICATORS } from './catalogue';
import { phaseLabel, phaseTone, hmText } from '@/components/dashboard-v2/schedule';
import IdeaComparisonPanel from './IdeaComparisonPanel';
import {
  contractLabel, fmtPrice, fmtQty, istHM, istHMS, lastCandlesRows, readoutText, timeframeButtons, timeframeLabel, TIMEFRAME_FOOTNOTE, MINE_STYLES,
} from './model';
import { whyTexts } from './teaching';
import { SHOW_DEFAULT, SHOW_GROUPS } from './display';

// T-1020: the keyboard / mouse hint is the readout's tooltip (it took a full line under the chart)
const KEYS_HINT = "Wheel scrolls the page · Ctrl + wheel zooms · click to focus, Esc releases · drag right for older candles · touch: two fingers pan, long-press shows the crosshair";

const LINE_STYLE_CSS = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];
const PANE_IDS = ['rsi14', 'atr14', 'adx14'];
const AGE_TONE = { LIVE: 'ok', STALE: 'action', FROZEN: 'action', CLOSED: 'info', UNAVAILABLE: 'critical' };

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
  const items = rows => <ul className={styles.railList}>
    {rows.map(it => (
      <li key={it.key}>
        <button type="button" className={styles.railItem} aria-current={selectedKey === it.key ? 'true' : undefined} onClick={() => onSelect(it)}>
          <span className={styles.railLabel}>{it.label}</span>
          {it.timeText && <small className={styles.ideaTime} data-testid="chart-v2-idea-time">{it.timeText}</small>}
          {it.sub && <small className={styles.dim}>{it.sub}</small>}
          {it.pnl && <small className={`${styles.num} ${styles.dim}`}>{it.pnl}</small>}
        </button>
      </li>
    ))}
  </ul>;
  return (
    <nav className={`${styles.rail} ${styles.side}`} aria-label="Symbols" data-side="rail">
      {sections.map(sec => (
        <details key={sec.id} className={styles.railSection} data-rail={sec.id} open={sec.id === 'indices'}>
          <summary className={styles.railHead}>{sec.title}<span className={styles.railCount}>{sec.items.length}</span></summary>
          {sec.items.length === 0 && <p className={styles.dim}>{sec.empty}</p>}
          {sec.id === 'ideas' && ideasError && <p className={styles.dim} role="status" data-testid="chart-v2-ideas-error">{ideasError}</p>}
          {sec.groups ? <div className={styles.ideaGroups}>
            {sec.groups.map(group => <details key={group.id} data-idea-group={group.id} open={group.id === 'active'}>
              <summary>{group.title}<span className={styles.railCount}>{group.items.length}</span></summary>
              {group.items.length ? items(group.items) : <p className={styles.dim}>No {group.title.toLowerCase()} ideas.</p>}
            </details>)}
          </div> : items(sec.items)}
        </details>
      ))}
      <form className={styles.stockForm} onSubmit={onStockSubmit} role="search">
        <label htmlFor="chart-v2-stock" className={styles.railHead}>Any stock <kbd>Ctrl K</kbd></label>
        <div className={styles.row}>
          <input id="chart-v2-stock" ref={stockRef} value={stockValue} maxLength={20} placeholder="e.g. RELIANCE" onChange={onStockChange} autoComplete="off" />
          <button type="submit" className={styles.btn}>Go</button>
        </div>
      </form>
    </nav>
  );
}

function Seg({ label, children }) {
  return <div className={styles.segWrap}><span className={styles.segLabel}>{label}</span><div className={styles.seg} role="group" aria-label={label}>{children}</div></div>;
}

function Toolbar({ view, basis, onBasis, range, onRange, timeframe, onTimeframe, loading, onRefresh, show = SHOW_DEFAULT, onToggleShow }) {
  const tfs = timeframeButtons(range);
  return (
    <div className={styles.toolbar} data-testid="chart-v2-toolbar">
      <h2 className={styles.symbol}>{view.title}</h2>
      {view.option && (
        <Seg label="Price">
          <button type="button" aria-pressed={basis === 'premium'} onClick={() => onBasis('premium')}>Premium</button>
          <button type="button" aria-pressed={basis === 'underlying'} onClick={() => onBasis('underlying')}>Underlying</button>
        </Seg>
      )}
      <Seg label="Range">
        {RANGES.map(r => <button key={r.id} type="button" aria-pressed={range === r.id} onClick={() => onRange(r.id)}>{r.label}</button>)}
      </Seg>
      <Seg label="Timeframe">
        {tfs.map(t => (
          <button key={t.id} type="button" aria-pressed={timeframe === t.id} aria-disabled={t.ok ? undefined : 'true'}
            aria-describedby={t.ok ? undefined : `tf-why-${t.id}`} data-off={t.ok ? undefined : 'true'}
            onClick={() => { if (t.ok) onTimeframe(t.id); }}>{t.label}</button>
        ))}
      </Seg>
      {onToggleShow && (
        <Seg label="Show">
          {SHOW_GROUPS.map(g => <button key={g.id} type="button" data-show={g.id} title={g.title} aria-pressed={!!show[g.id]} onClick={() => onToggleShow(g.id)}>{g.label}</button>)}
        </Seg>
      )}
      {onToggleShow && (
        <details className={styles.overlayMenu} data-testid="chart-v2-overlay-menu">
          <summary>Overlays</summary>
          <div role="group" aria-label="Trade and idea overlays">
            <button type="button" data-show="mine" aria-pressed={!!show.mine} onClick={() => onToggleShow('mine')}>My trades</button>
            <button type="button" data-show="ideas" aria-pressed={!!show.ideas} onClick={() => onToggleShow('ideas')}>Ideas</button>
          </div>
        </details>
      )}
      <button type="button" className={styles.btn} onClick={onRefresh} aria-busy={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
    </div>
  );
}

// T-610: the timeframe reasons are prose, so they sit under the chart (aria-describedby still points at them).
function TimeframeWhy({ range }) {
  const off = timeframeButtons(range).filter(t => !t.ok);
  return (
    <div className={styles.tfWhy} data-testid="chart-v2-tf-why">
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
    <section className={styles.card} aria-labelledby="chart-v2-ind">
      <h2 id="chart-v2-ind" className={styles.cardHead}>Indicators <span className={styles.dim}>closed candles only</span></h2>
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

function LevelsCard({ groupsOn, show, onToggle, onFocusLevel, lines, mineNotes, hasTrade, why, trendReason = '' }) {
  const groups = LEVEL_GROUPS.filter(g => g.id !== 'idea');
  return (
    <section className={styles.card} aria-labelledby="chart-v2-lv">
      <h2 id="chart-v2-lv" className={styles.cardHead}>Levels <span className={styles.dim}>read-only</span> <Why label="levels" text={why.levels} /></h2>
      <ul className={styles.toggles}>
        {groups.map(g => (
          <li key={g.id}><button type="button" className={styles.chip} aria-pressed={!!groupsOn[g.id]} title={g.label}
            onClick={() => onToggle(g.id)}>{g.label.split(' (')[0]}</button></li>
        ))}
      </ul>
      <ul className={styles.levelList} aria-label="Levels drawn">
        {lines.length === 0 && <li className={styles.dim}>No levels drawn. Switch a level group on.</li>}
        {lines.map(l => (
          <li key={l.id} data-group={l.group}>
            <button type="button" className={styles.levelButton} data-testid="chart-v2-level" aria-label={`Focus chart on ${l.title} at ${fmtPrice(l.price)}`} onClick={() => onFocusLevel(l)}>
              <i className={styles.swatch} style={{ borderTopColor: l.color, borderTopStyle: LINE_STYLE_CSS[l.lineStyle] || 'solid', borderTopWidth: (l.lineWidth || 1) + 1 }} />
              <span className={styles.num}>{l.title}</span><span className={styles.levelPrice}>{fmtPrice(l.price)}</span>
            </button>
          </li>
        ))}
      </ul>
      {hasTrade && show?.mine && mineNotes.map(n => <p key={n} className={styles.reason} data-mine-note>{n}</p>)}
      {hasTrade && <p className={styles.dim}>My trade lines are drawn {styleWord(MINE_STYLES.avg)} white and red/green, never amber like PDH/PDL. <Why label="open average and first entry" text={why.average} /></p>}
      {groupsOn.trend !== false && trendReason && <p className={styles.reason} data-testid="chart-v2-trend-reason">{trendReason}</p>}
    </section>
  );
}
const styleWord = s => (s.lineStyle === 0 ? 'solid' : 'dashed');

function OnSymbolCard({ view, fills, fillsAsOfText, symbolIdeas, lastPrice }) {
  const t = view.trade;
  return (
    <section className={styles.card} aria-labelledby="chart-v2-on">
      <h2 id="chart-v2-on" className={styles.cardHead}>On this symbol</h2>
      {t ? (
        <>
          <p className={styles.strong}>{contractLabel(t)}</p>
          <dl className={styles.kv}>
            <div><dt>Position</dt><dd>{t.side} {fmtQty(t.quantity)} · {t.status === 'OPEN' ? 'open' : 'closed today'}</dd></div>
            <div><dt>{t.status === 'OPEN' ? 'Open average' : 'Entry average'}</dt><dd>{fmtPrice(t.status === 'OPEN' ? t.avg_price : (t.entry_price ?? t.avg_price))}</dd></div>
            <div><dt>First entry (anchor)</dt><dd>{fmtPrice(t.anchor_entry)}</dd></div>
            {t.status === 'CLOSED' && <div><dt>Exit average</dt><dd>{fmtPrice(t.exit_price)}</dd></div>}
            <div><dt>Stop at entry</dt><dd>{fmtPrice(t.levels_at_entry?.stop ?? (t.levels?.status === 'AVAILABLE' ? t.levels?.stop : null))}</dd></div>
            <div><dt>Stop now</dt><dd>{fmtPrice(t.levels?.current_stop)}</dd></div>
            <div><dt>P&amp;L</dt><dd>{t.status === 'OPEN' ? fmtPrice(t.pnl) : fmtPrice(t.realised)} <small>gross, before charges</small></dd></div>
            <div><dt>Basis</dt><dd>{t.avg_basis || t.pnl_basis || 'UNKNOWN'}</dd></div>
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
    <div className={styles.tables} data-testid="chart-v2-table">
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
export function ChartV2View(p) {
  const { d, view } = p;
  const why = whyTexts({ freezeStart: hmText(p.d.times?.indexFrozen?.[0] ?? p.d.times?.auction?.[0]), freezeEnd: hmText(p.d.times?.indexFrozen?.[1] ?? p.d.times?.auction?.[1]), foClose: hmText(p.d.times?.foCont?.[1]) });
  const z = d.zones.at(-1);
  const show = p.show || SHOW_DEFAULT;
  const shownLines = p.shownLines || d.lines;   // T-521: the lists name only the lines the "Show:" toggles leave on the chart
  const panes = show.indicators ? PANE_IDS.filter(id => p.indOn[id] && d.rules.other.ok).length : 0;
  return (
    <div className={styles.root} data-testid="chart-v2">
      <PageHeader title="Charts" />
      <div className={styles.strip} data-testid="chart-v2-status">
        <strong>Charts</strong>
        <span className={`${styles.pill} ${styles.session}`} data-tone={p.sessionReady === false ? undefined : phaseTone(d.phase.id)} aria-busy={p.sessionReady === false}>
          {p.sessionReady === false ? 'Reading session…' : phaseLabel(d.phase)}</span>
        <span className={styles.pill} data-tone={AGE_TONE[d.age.tone]} data-age={d.age.tone} data-testid="chart-v2-last-price" title={d.age.title}>Last {d.lastPrice === null ? '—' : fmtPrice(d.lastPrice)} · {d.age.text}</span>
        <span className={styles.pill} data-tone={p.liveStatus === 'LIVE' ? 'live' : 'stale'} data-testid="chart-v2-stream-status">Kite stream · {p.liveStatus || 'CONNECTING'}</span>
        <span className={`${styles.pill} ${styles.readOnly}`} data-tone="decide">READ-ONLY</span>
        <span className={styles.grow} />
      </div>
      <Toolbar view={view} basis={p.basis} onBasis={p.onBasis} range={p.range} onRange={p.onRange} timeframe={p.timeframe}
        onTimeframe={p.onTimeframe} loading={p.loading} onRefresh={p.onRefresh} show={show} onToggleShow={p.onToggleShow} />
      <div className={styles.grid}>
        <Rail sections={p.sections} ideasError={p.ideasError} selectedKey={p.selectedKey} onSelect={p.onSelect} stockValue={p.stockValue}
          onStockChange={p.onStockChange} onStockSubmit={p.onStockSubmit} stockRef={p.stockRef} />
        <section className={styles.main} aria-label="Chart">
          {/* T-610/T-641: controls live in one full-width row above the grid; only an honest empty state may precede
              the chart. Every other note sits below the chart. */}
          <div className={styles.stage} data-testid="chart-v2-stage">
            {d.empty && <div className={`${styles.banner} ${styles.slim}`} data-kind={d.empty.kind} data-testid="chart-v2-empty" role={d.empty.kind === 'kite' || d.empty.kind === 'error' ? 'alert' : 'status'}>
              {d.empty.text}{d.empty.retry && <> <button type="button" className={styles.btn} onClick={p.onRefresh} disabled={p.loading}>Retry</button></>}{d.empty.reconnect && <> <a href="/system">Open System</a></>}
            </div>}
            <div className={`${styles.frame} ${p.comparisonPair || p.tradePair ? styles.pairedFrame : ''}`} data-panes={panes} data-focused-level={p.focusedLevel || undefined} data-live-candle={p.liveCandleTime || undefined} data-trend={p.trendState || undefined}
              data-session-divider={p.sessionDividerDate || undefined} data-ema20-points={p.d.indicators.ema20?.filter(value => value !== null).length || 0} data-testid="chart-v2-frame">
              <div className={styles.chartPair} data-testid={p.comparisonPair ? 'chart-v2-pair' : p.tradePair ? 'chart-v2-trade-pair' : undefined} data-paired={p.comparisonPair || p.tradePair ? 'true' : 'false'}>
                <section className={styles.chartPane} aria-label={p.comparisonPair ? 'Underlying chart' : p.tradePair ? 'Option premium chart' : 'Price chart'} data-testid={p.comparisonPair ? 'chart-v2-underlying-pane' : p.tradePair ? 'chart-v2-trade-premium-pane' : undefined}>
                  {p.comparisonPair && <h2>{p.comparisonPair.underlying.label} · underlying</h2>}
                  {p.tradePair && <h2>{view?.title || 'Your trade'} · premium (your levels)</h2>}
                  {p.chartSlot}
                </section>
                {p.comparisonPair && <IdeaComparisonPanel idea={p.comparisonIdea} identity={p.comparisonPair.option} indOn={p.indOn} groupsOn={p.groupsOn} show={show} />}
                {p.tradePair && <IdeaComparisonPanel idea={null} identity={p.tradePair.underlying} role="underlying" indOn={p.indOn} groupsOn={p.groupsOn} show={show} />}
              </div>
            </div>
            {p.comparisonIdea && !p.comparisonPair && <div className={styles.banner} role="status">The option contract is missing from this idea, so its chart cannot be selected safely.</div>}
          </div>
          <div className={styles.below} data-testid="chart-v2-below">
            <div className={styles.readoutRow}>
              <p className={styles.readout} aria-live="polite" data-testid="chart-v2-readout" title={KEYS_HINT}>{p.readout || 'Click the chart, then ← → steps one candle.'}</p>
              <p className={styles.legend} data-testid="chart-v2-legend" title={`${view.chartSymbol} · ${timeframeLabel(p.timeframe)} · ${d.legend}`}>
                <span className={styles.num}>{view.chartSymbol} · {timeframeLabel(p.timeframe)} · {d.legend}</span> <Why label="forming candle" text={why.forming} />
                {d.weekly && <> · <span>indicators on 1D only</span> <Why label="1W built from daily" text={why.weekly} /></>}
              </p>
              <button type="button" className={`${styles.btn} ${styles.inlineBtn}`} aria-expanded={p.showTable} onClick={p.onToggleTable}>Levels and last 20 candles</button>
              {/* T-1051 (owner 18 Oct: notes under the chart cut off in a tiny scroll strip): the long reference text folds into
                  one line, so everything under the chart shows in full and the chart keeps its height */}
              <details className={styles.about} data-testid="chart-v2-about">
                <summary>About · not a signal</summary>
                <TimeframeWhy range={p.range} />
                <p className={styles.disclaimer} data-testid="chart-v2-disclaimer">
                  Research and monitoring only; not a buy or sell signal. Kite candles via the MarketMind server (forming candle from
                  WebSocket ticks); indicators and levels use closed candles; all lines are read-only. Your trades: Trade Tracker fills (FILLS_FIFO_V1), P&amp;L gross before charges.
                </p>
              </details>
            </div>
            {d.underlyingNote && <div className={styles.banner} data-kind="frozen" role="status">{d.underlyingNote} <Why label="frozen zone" text={why.frozen} /></div>}
            {p.note && <div className={styles.banner} data-kind="info" role="status">{p.note}</div>}
            {d.closedNote && <div className={styles.banner} data-kind="info" role="status">{d.closedNote}</div>}
            {z && (
              <p className={styles.freeze} data-testid="chart-v2-freeze">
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
          <IndicatorsCard indOn={p.indOn} onToggle={p.onToggleInd} onAllOff={p.onAllOff} rules={d.rules} why={why} indexSeries={d.indexSeries} />
          <LevelsCard trendReason={d.trend?.reason || ''} groupsOn={p.groupsOn} show={show} onToggle={p.onToggleGroup} onFocusLevel={p.onFocusLevel} lines={shownLines} mineNotes={d.mineNotes} hasTrade={!!view.trade} why={why} />
          <OnSymbolCard view={view} fills={d.fills} fillsAsOfText={d.fillsAsOf} symbolIdeas={p.symbolIdeas || []}
            lastPrice={d.lastPrice} />
        </aside>
      </div>
    </div>
  );
}

export { istHM };
