// The Charts page's side cards and the candle table (presentational, no effects, no network): labels, numbers and one
// status word; a figure's source or rule sits behind its "?" in one line (owner 10 Nov 2026: a "?" only for a figure). A part that could not be read says so with its reason.
import {useState} from 'react';
import {fixed, signedNumber} from '@/lib/ui-core/money.js';
import {DataTable, Loading} from '@/components/ui';
import EmptyState from '@/components/ui/EmptyState';
import {ideaContractWords} from '@/lib/chart-history';
import {positionPriceStatus} from '@/lib/live-prices';
import {levelName} from './display';
import {CLOSED_CHIP} from '@/lib/data-freshness';
import {INTERVAL_SECONDS, candleEnd, contractLabel, fmtQty, isIntraday, istDate, istHM, lastCandlesRows, readoutText, timeframeLabel} from './model';
import {changeFromOpen} from './chart-kpis';
import {dayWords} from '@/lib/ist-format';
import styles from './LiveChart.module.css';

const LINE_STYLE_CSS = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];

/** The one "?" of a label: one short line, shown on press. */
export function Help({text, label}) {
  const [open, setOpen] = useState(false);
  return (
    <span className={styles.whyWrap}>
      <button type="button" className={styles.why} aria-expanded={open} aria-label={`Help: ${label}`} title={label} onClick={() => setOpen(o => !o)}>?</button>
      {open && <span className={styles.whyText} role="note">{text}</span>}
    </span>
  );
}

/** A part of the chart view that could not be read: "<what> could not be read (<reason>)". */
export function ReadProblem({text, testid}) {
  return text ? <p className={styles.reason} role="status" data-testid={testid} data-state="unreadable">{text}</p> : null;
}

export function LevelsCard({onFocusLevel, lines, mineNotes, hasTrade, show, why, loading = false}) {
  return (
    <section className={styles.card} aria-labelledby="live-chart-lv" tabIndex={0}>
      <h2 id="live-chart-lv" className={styles.cardHead}>Levels <Help label="levels" text={why.levels} /></h2>
      <ul className={styles.levelList} aria-label="Levels">
        {lines.map(l => {
          // UI WP-2 (spec CH3): the plain name ("Yesterday high"); the canvas code (PDH) is in the tooltip
          const n = levelName(l.title);
          return (
          <li key={l.id} data-group={l.group}>
            <button type="button" className={styles.levelButton} data-testid="live-chart-level" data-code={n.code || undefined} aria-label={`Focus chart on ${n.name} at ${fixed(l.price)}`}
              title={[n.code, l.source].filter(Boolean).join(' · ') || undefined} onClick={() => onFocusLevel(l)}>
              <i aria-hidden="true" className={styles.swatch} style={{borderTopColor: l.color, borderTopStyle: LINE_STYLE_CSS[l.lineStyle] || 'solid', borderTopWidth: (l.lineWidth || 1) + 1}} />
              <span className={styles.levelName}>{n.code ? n.name : <span className={styles.num}>{l.title}</span>}</span>
              <span className={styles.levelPrice}>{fixed(l.price)}</span>
            </button>
          </li>);
        })}
      </ul>
      {lines.length === 0 && loading ? <Loading label="Loading the levels" lines={2} /> : null}
      {lines.length === 0 && !loading ? <EmptyState title="No levels drawn" reason="Switch a group on in the Lines menu." /> : null}
      {hasTrade && show?.mine ? mineNotes.map(n => <p key={n} className={styles.reason} data-mine-note>{n}</p>) : null}
      {hasTrade ? <p className={styles.dim}>Your lines: solid; market levels: grey dashes <Help label="open average and first entry" text={why.average} /></p> : null}
    </section>
  );
}

export function HighLowCard({facts, price = null, timeframe, loading = false, closed = false, today = null, schedule = null, freezeKind = null}) {
  const move = changeFromOpen(facts, price, closed ? null : today);   // T-4169: today's date: an earlier session has no change from today's open   // T-3997: the same price and rule as the Price now tile
  return (
    <section className={styles.card} aria-labelledby="live-chart-sess" data-testid="live-chart-session-facts">
      {/* UI WP-2 (spec CH2): off-market the last session's values, labelled with the one closed words */}
      <h2 id="live-chart-sess" className={styles.cardHead}>High-low{closed && facts ? <span className="ui-chip" data-tone="info" data-testid="live-chart-closed-chip">{CLOSED_CHIP}</span> : null}</h2>
      {!facts && loading ? <Loading label="Loading the high-low" lines={2} /> : !facts ? <EmptyState title="No closed candle yet" today /> : (
        <dl className={`${styles.kv} fit-grid`}>
          <div><dt>High / low</dt><dd className={styles.num}>{fixed(facts.high)} / {fixed(facts.low)}</dd></div>
          <div><dt>Range</dt><dd className={styles.num}>{fixed(facts.range)}</dd></div>
          <div><dt>From open</dt><dd className={styles.num} data-testid="live-chart-from-open" title="From the session open to the price now, as the Price now tile" data-dir={move?.change > 0 ? 'up' : move?.change < 0 ? 'down' : undefined}>
            {move ? `${signedNumber(move.change)}${move.pct === null ? '' : ` (${signedNumber(move.pct, 2, '%')})`}` : '—'}</dd></div>
          {/* T-3990: day and week candles have no time of day; their candles are named by date */}
          <div><dt>Candles</dt><dd className={styles.num}>{facts.candles} · {isIntraday(timeframe) ? `${istHM(facts.firstTime)}–${istHM(candleEnd(facts.lastTime, timeframe, schedule, freezeKind))}`
            : dayWords(istDate(facts.lastTime))}</dd></div>
        </dl>
      )}
    </section>
  );
}

export function IdeasCard({ideas, loading = false, problem = ''}) {
  return (
    <section className={styles.card} aria-labelledby="live-chart-ideas" data-testid="live-chart-ideas">
      <h2 id="live-chart-ideas" className={styles.cardHead}>Ideas on this chart</h2>
      <ReadProblem text={problem} testid="live-chart-ideas-problem" />
      {ideas.length ? <ul className={styles.fillList}>
        {ideas.map(i => <li key={i.idea_id ?? i.id ?? i.symbol}>{i.kind === 'OPTION' ? 'Option' : 'Stock'} · {String(i.status || '').toLowerCase()}
          {i.underlying_invalidation != null ? ` · ${i.kind === 'OPTION' ? 'index stop' : 'stop'} ${fixed(i.underlying_invalidation)}` : ''}{ideaContractWords(i).name ? ` · ${ideaContractWords(i).name}` : ''}</li>)}
      </ul> : loading ? <Loading label="Loading the ideas" lines={1} /> : problem ? null : <EmptyState title="No idea on this chart" today />}
      <p><a href="/ideas">Ideas ›</a></p>
    </section>
  );
}

/** Your leg on this chart: contract, side, quantity, its price word, whether its fills could be read. T-4056: always drawn. */
export function TradeCard({trade: t, nowMs, fills = [], journalProblem = '', samePositions = null, onSelect = null, positionsProblem = ''}) {
  if (!t) return <NoPositionCard rows={samePositions} onSelect={onSelect} problem={positionsProblem} />;
  const price = t.status === 'OPEN' && t.price && Number.isFinite(Number(t.price.ltp)) ? positionPriceStatus(t, null, Number.isFinite(nowMs) ? nowMs : Date.now()) : null;
  return (
    <section className={styles.card} aria-labelledby="live-chart-on" data-testid="live-chart-your-trade">
      <h2 id="live-chart-on" className={styles.cardHead}>Your trade</h2>
      <p className={styles.strong}>{contractLabel(t)} <span className={styles.dim}>{t.side} {fmtQty(t.quantity)} · {t.status === 'OPEN' ? 'open' : 'closed'}</span></p>
      {price ? <p data-testid="live-chart-position-price">{fixed(t.price.ltp)} <small title={price.title}>{price.text}</small></p> : null}
      {journalProblem ? <ReadProblem text={journalProblem} testid="live-chart-journal-problem" />
        : <p className={styles.dim} data-testid="live-chart-fills">{fills.length === 0 && t.status === 'OPEN' ? 'Fills not read' : `Fills ${fills.length}`}</p>}
      <p><a href="/trades">Trades ›</a></p>
    </section>
  );
}

/** No leg is linked to the chart shown: said plainly, with your open legs on the same underlying (a click opens that
 *  contract's chart). Before the positions answer (`rows` null): reading them, or why they could not be read. */
function NoPositionCard({rows, onSelect, problem}) {
  return (
    <section className={styles.card} aria-labelledby="live-chart-none" data-testid="live-chart-no-position">
      <h2 id="live-chart-none" className={styles.cardHead}>Your trade</h2>
      {!rows ? (problem ? <ReadProblem text={`Your positions could not be read (${problem})`} testid="live-chart-positions-problem" /> : <Loading label="Reading your positions" lines={1} />) : <p className={styles.strong}>No position linked to this chart</p>}
      {!rows ? null : rows.length ? <>
        <p className={styles.dim}>Open on the same underlying:</p>
        <ul className={styles.fillList} data-testid="live-chart-same-underlying">{rows.map(r => <li key={r.key}>
          <button type="button" className="ui-chip" onClick={() => onSelect?.(r)} data-key={r.key}>{r.label}</button> <span className={styles.dim}>{r.sub}</span></li>)}</ul>
      </> : <p className={styles.dim}>No open position on the same underlying</p>}
    </section>
  );
}

export function CandleTable({closed, timeframe, indexSeries}) {
  const rows = lastCandlesRows(closed, 20);
  // UI WP-2 (one design): the one table (components/ui DataTable: sorting, stacked rows on a phone)
  const columns = [
    {key: 'time', header: 'Time', render: c => readoutText(c, timeframe, {index: indexSeries}).split(' · ')[0], sortValue: c => c.time},
    {key: 'open', header: 'Open', align: 'end', render: c => fixed(c.open), sortValue: c => c.open},
    {key: 'high', header: 'High', align: 'end', render: c => fixed(c.high), sortValue: c => c.high},
    {key: 'low', header: 'Low', align: 'end', render: c => fixed(c.low), sortValue: c => c.low},
    {key: 'close', header: 'Close', align: 'end', render: c => fixed(c.close), sortValue: c => c.close},
    {key: 'volume', header: 'Volume', align: 'end', render: c => (indexSeries ? '—' : fmtQty(c.volume)), sortValue: c => (indexSeries ? null : c.volume)},
  ];
  return (
    <div className={styles.tables} data-testid="live-chart-table">
      <p className={styles.dim}>Last {rows.length} closed candles ({timeframeLabel(timeframe)})</p>
      <DataTable columns={columns} rows={rows} rowKey={c => String(c.time)} label={`Last ${rows.length} closed candles`} />
    </div>
  );
}
