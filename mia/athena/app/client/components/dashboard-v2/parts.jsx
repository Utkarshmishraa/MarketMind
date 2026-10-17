'use client';
// T-395 Dashboard v2 presentational parts. Props in, markup out: no fetching, no clock (tested with static rendering).
// T-552: one screen, visuals over text (index tiles with a day-range bar, breadth bar, treemap-like heatmap, sector and
// mover bars, KPI tiles and count chips). Every visual is drawn from data already on the page; none is invented.
import Link from 'next/link';
import styles from './DashboardV2.module.css';
import PnlContractFigures from '../personal/PnlContractFigures';
import LiveValue from './LiveValue';
import {
  LOADING, UNAVAILABLE, dir, fromOpen, indexName, indexPercentText, isNum, price, rupees, signedPct, signedPts,
} from './model';
import {GLOSSARY, TOUR} from './teaching';

// ── teaching ────────────────────────────────────────────────────────────────────────────────────────────────────
export function Why({id, label, text, open, onToggle}) {
  return (
    <span className={styles.whyWrap}>
      <button type="button" className={styles.why} title={text} aria-expanded={open} aria-controls={`why-${id}`} aria-label={`Why: ${label}`}
        onClick={() => onToggle(open ? '' : id)}>why?</button>
      {open && <span id={`why-${id}`} role="note" className={styles.whyText}>{text}</span>}
    </span>
  );
}

export function LearnNote({on, children}) {
  return on ? <p className={styles.learn} role="note"><b>Learn</b> {children}</p> : null;
}

export function GlossaryPanel({onClose}) {
  return (
    <section className={styles.glossary} aria-label="Glossary">
      <div className={styles.cardHead}><h2>Glossary · this page</h2><button type="button" className={styles.btn} onClick={onClose}>Close</button></div>
      <dl>{GLOSSARY.map(([term, text]) => <div key={term}><dt>{term}</dt><dd>{text}</dd></div>)}</dl>
    </section>
  );
}

export function TourBar({step, onNext, onSkip}) {
  if (!step) return null;
  return (
    <div className={styles.tour} role="status" aria-live="polite">
      <b>Tour {step} of {TOUR.length}</b><span>{TOUR[step - 1]}</span>
      <button type="button" className={styles.btn} onClick={onNext}>{step >= TOUR.length ? 'Done' : 'Next'}</button>
      <button type="button" className={`${styles.btn} ${styles.ghost}`} onClick={onSkip}>Skip</button>
    </div>
  );
}

// ── top bar: phase, data age, teaching controls, readiness ─────────────────────────────────────────────────────
export function TopBar({phaseText, phaseTone, kiteAge, learn, onLearn, onTour, onGlossary, readiness}) {
  return (
    <header className={styles.top}>
      <h1 className={styles.srOnly}>Dashboard</h1>
      <span className={styles.pill} data-tone={phaseTone} data-testid="phase-pill">{phaseText}</span>
      <span className={styles.pill} data-tone={kiteAge.stale ? 'action' : kiteAge.closed ? 'info' : 'ok'} data-testid="kite-age" title={kiteAge.title}>
        Kite indices · {kiteAge.text}</span>
      {/* T-663: while the checks load, the reserve holds an invisible copy of a typical answer, so it wraps (or not) at
          every width the way the answer will, and the answer replacing it moves nothing below the top bar */}
      {readiness ? <ReadinessLine line={readiness} /> : <span className={`${styles.pill} ${styles.readinessReserve}`} aria-hidden="true">
        <span className={styles.reserveText}>Checks 0/0 · all pass → Session and checks</span></span>}
      <span className={styles.grow} />
      <button type="button" className={styles.btn} aria-pressed={learn} onClick={onLearn}>Learn {learn ? 'ON' : 'OFF'}</button>
      <button type="button" className={styles.btn} onClick={onGlossary}>Glossary</button>
      <button type="button" className={`${styles.btn} ${styles.desktopOnly}`} onClick={onTour}>Tour</button>
    </header>
  );
}

export function ReadinessLine({line}) {
  return (
    <Link href="/session" className={`${styles.pill} ${styles.readiness}`} data-tone={line.tone} data-testid="readiness" title={line.text} aria-label={line.text}>
      {line.text} → Session and checks
    </Link>
  );
}


// ── pre-open card: market facts only (gap, VIX, events); readiness is one line owned by Session control ─────────
export function PreOpenCard({phaseId, gaps, vix, events, prevRanges, learn}) {
  return (
    <section className={styles.card} aria-label="Before you trade" data-region="pre">
      <div className={styles.cardHead}><h2>{phaseId === 'OPENING' ? 'The open' : 'Pre-open · before you trade'}</h2>
        <span className={styles.from}>market facts only</span></div>
      <dl className={styles.kv}>
        {gaps.map(g => <div key={g.symbol}><dt>{phaseId === 'PREOPEN' ? `Indicative pre-open ${g.name} vs previous close` : `Gap ${g.name} (open vs previous close)`}</dt>
          <dd data-unavailable={g.text.startsWith(UNAVAILABLE) || undefined} data-dir={dir(g.value)}>{g.text}</dd></div>)}
        <div><dt>India VIX</dt><dd>{vix.preopen ? vix.sub : `${vix.main} · ${vix.sub}`}</dd></div>
        {prevRanges.map(r => <div key={r.symbol}><dt>Previous day {r.name}</dt><dd data-unavailable={r.text.startsWith(UNAVAILABLE) || undefined}>{r.text}</dd></div>)}
        <div><dt>NIFTY futures pre-open</dt><dd data-unavailable>{UNAVAILABLE} · no endpoint provides the F&amp;O pre-open price</dd></div>
        <div><dt>GIFT Nifty</dt><dd data-unavailable>not available from Kite</dd></div>
        <div className={styles.wide}><dt>Events today</dt><dd data-unavailable={events.text.startsWith(UNAVAILABLE) || undefined}>{events.text}</dd></div>
      </dl>
      <LearnNote on={learn}>A gap only exists once pre-open prices are discovered. Until then it reads UNAVAILABLE: a number shown earlier would be invented.</LearnNote>
    </section>
  );
}


// ── indices: one tile per index (T-552: visuals, not a table) ─────────────────────────────────────────────────────
export function RangeBar({low, high, last, previous, open}) {
  const ok = [low, high, last].every(isNum) && Number(high) > Number(low);
  if (!ok) return <span className={styles.range} aria-label="Day range unavailable" data-testid="index-range" data-viz />;
  const pos = v => `${Math.min(100, Math.max(0, ((Number(v) - Number(low)) / (Number(high) - Number(low))) * 100))}%`;
  const inside = v => isNum(v) && Number(v) >= Number(low) && Number(v) <= Number(high);
  return (
    <span className={styles.range} role="img" data-testid="index-range" data-viz
      aria-label={`Day range ${price(low)} to ${price(high)}, last ${price(last)}${isNum(open) ? `, open ${price(open)}` : ''}${isNum(previous) ? `, previous close ${price(previous)}` : ''}`}>
      {inside(previous) && <i className={styles.markPrev} style={{left: pos(previous)}} />}
      {inside(open) && <i className={styles.markOpen} style={{left: pos(open)}} data-testid="open-marker" />}
      <b style={{left: pos(last)}} />
    </span>
  );
}

/** Tile tint from the move: the up/down token mixed into the surface, stronger for a bigger move (2 % = full). */
export function moveTint(move, stale = false, base = 'var(--s2)') {
  if (!isNum(move)) return undefined;
  const strength = Math.round((12 + Math.min(1, Math.abs(Number(move)) / 2) * 48) * (stale ? 0.45 : 1));
  return `color-mix(in srgb, ${Number(move) >= 0 ? 'var(--up)' : 'var(--down)'} ${strength}%, ${base})`;
}

export function IndexTile({row, phase, selected, can, onSelect, stale, rowAge}) {
  const fo = fromOpen(row, phase);
  const name = indexName(row);
  const rangeAvailable = isNum(row.low) && isNum(row.high)
    && (Number(row.high) > Number(row.low) || !['EARLY', 'PREOPEN'].includes(phase?.id));
  const body = (
    <>
      <span className={styles.idxName} title={name}>{name}</span>
      <LiveValue className={`${styles.idxLast} ${styles.num}`} value={row.last}>{price(row.last)}</LiveValue>
      <LiveValue className={`${styles.idxChg} ${styles.num}`} value={row.change} direction={dir(row.change)}>{signedPts(row.change)} · {indexPercentText(row)}</LiveValue>
      <RangeBar low={row.low} high={row.high} last={row.last} previous={row.previous_close} open={row.open} />
      <span className={`${styles.idxRange} ${styles.num}`} title="Today's low and high"><span>L {rangeAvailable ? price(row.low) : '—'}</span><span>H {rangeAvailable ? price(row.high) : '—'}</span></span>
      {fo && <span className={`${styles.idxOpen} ${styles.num}`} data-dir={dir(fo.pts)} title="Last vs today's open">from open {signedPts(fo.pts)} ({signedPct(fo.pct)})</span>}
      <small className={`${styles.phoneAge} ${styles.freshChip}`} title="Age of this Kite index price; low and high are today's range.">{rowAge(row)} <span aria-label="About this index">ⓘ</span></small>
    </>
  );
  const common = {className: styles.idxTile, 'data-dir': dir(row.percent_change), 'data-stale': stale || undefined,
    style: stale ? undefined : {borderTopColor: Number(row.percent_change) > 0 ? 'var(--up)' : Number(row.percent_change) < 0 ? 'var(--down)' : 'var(--line2)'}};
  return can
    ? <button type="button" {...common} aria-pressed={selected} onClick={() => onSelect(row.provider)}
      title={`Load the ${name} companies in the heatmap`}>{body}</button>
    : <div {...common}>{body}</div>;
}

/** Breadth as one stacked bar: advancing, unchanged (only when the quoted count is supplied), declining. */
export function BreadthBar({breadth}) {
  if (!isNum(breadth.advances) || !isNum(breadth.declines)) return null;
  const quoted = isNum(breadth.quoted) && breadth.quoted >= breadth.advances + breadth.declines ? breadth.quoted : breadth.advances + breadth.declines;
  if (!quoted) return null;
  const flat = quoted - breadth.advances - breadth.declines;
  const w = v => `${(v / quoted) * 100}%`;
  return (
    <span className={styles.breadthBar} role="img" data-testid="breadth-bar" data-viz
      aria-label={`${breadth.advances} advancing, ${breadth.declines} declining${flat ? `, ${flat} unchanged` : ''} of ${quoted} quoted`}>
      <i data-dir="up" style={{width: w(breadth.advances)}} />
      {flat > 0 && <i data-flat style={{width: w(flat)}} />}
      <i data-dir="down" style={{width: w(breadth.declines)}} />
    </span>
  );
}

/**
 * The market in one line: a tile per index (click loads its companies), India VIX and breadth. On the phone the
 * "Needs you" and "Your day" tiles join the line (in the top four); on the PC they sit in the desk panel.
 */
export function MarketLine({rows, loading, kpis, breadth, phase, fresh, frozen, selected, selectable, onSelect, rowAge, why, onWhy}) {
  const k = Object.fromEntries(kpis.map(x => [x.id, x]));
  const stale = fresh.stale || Boolean(frozen);
  const kpiTile = (id, extra = null) => {
    const x = k[id];
    if (!x) return null;
    return (
      <div key={id} className={styles.kpi} data-kpi={id} data-stale={x.stale || undefined}>
        <span className={styles.kpiHead}>{x.href ? <Link href={x.href}>{x.label}</Link> : x.label}
          <Why id={x.id} label={x.label} text={x.why} open={why === x.id} onToggle={onWhy} /></span>
        <LiveValue as="b" className={styles.num} value={x.main} direction={x.tone} data-unavailable={String(x.main).startsWith(UNAVAILABLE) || undefined} data-loading={x.main === LOADING || undefined}>{x.main}</LiveValue>
        {extra}
        <small>{x.sub}</small>
      </div>
    );
  };
  return (
    <div className={styles.marketLine} role="group" aria-label="The market in one line">
      <div className={styles.idxGroup} data-region="idx" title={fresh.title} aria-label={`Indices · ${frozen || fresh.text}`}>
        {/* T-663: keyed, so React mounts the empty tile fresh instead of re-classing the skeleton's nodes (a moved node) */}
        {!rows.length && loading ? <div key="idx-loading" className={`${styles.idxTileSkeletonGroup} ${styles.idxEmpty}`} role="status" aria-label="Loading indices">
          <span className={styles.srOnly}>Loading indices…</span>{Array.from({length: 4}, (_, i) => <i key={i} className={styles.idxTileSkeleton} />)}
        </div> : !rows.length ? <div key="idx-empty" className={`${styles.kpi} ${styles.idxEmpty}`} data-kpi="nifty"><span className={styles.kpiHead}>Indices
          <Why id="nifty" label="NIFTY 50" text={k.nifty?.why} open={why === 'nifty'} onToggle={onWhy} /></span>
          <b data-unavailable>{UNAVAILABLE}</b><small>{fresh.error || 'Loading index levels…'}</small></div>
          : rows.map(row => {
            const can = Boolean(row.provider) && selectable.has(row.provider);
            return <IndexTile key={row.symbol} row={row} phase={phase} can={can} selected={can && row.provider === selected} onSelect={onSelect} stale={stale} rowAge={rowAge} />;
          })}
        {rows.length > 0 && <span className={styles.idxWhy}><Why id="nifty" label="NIFTY 50" text={k.nifty?.why} open={why === 'nifty'} onToggle={onWhy} /></span>}
      </div>
      {kpiTile('vix')}
      {kpiTile('breadth', <BreadthBar breadth={breadth} />)}
      {kpiTile('needs')}
      {kpiTile('day')}
    </div>
  );
}

// ── heatmap: sector blocks that share the panel like a treemap and fill it ───────────────────────────────────────
const pricedItem = i => isNum(i.dayChangePct) && i.quoteStatus !== 'MISSING';

export function HeatBand({universe, groups, mode, onMode, choices, more, selected, onSelect, onOpen, frozen, fresh, learn}) {
  const greyAll = Boolean(frozen) || fresh.stale;
  return (
    <section className={`${styles.card} ${styles.panel} ${styles.heat}`} aria-label={`${universe.name || 'Index'} companies, price move only`} data-region="heat" data-tour="2">
      <div className={styles.cardHead}>
        <h2>{universe.name || 'Index'} companies</h2>
        <button type="button" className={styles.why} aria-label="About heatmap" title="Company price moves grouped by sector. Colours show moves, not recommendations; each symbol appears once.">ⓘ</button>
        <span className={styles.from}>price move only, not a recommendation</span>
      </div>
      <div className={styles.cardHead}>
        <label className={styles.from}>Index{' '}
          <select className={styles.select} aria-label="Heatmap index" value={selected} onChange={e => e.target.value && onSelect(e.target.value)}>
            {!choices.some(c => c.value === selected) && !more.some(r => r.provider_symbol === selected) && <option value={selected}>{selected.replace(/^NSE:/, '')}</option>}
            {choices.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
            {more.length > 0 && <optgroup label="More indices">{more.map(r => <option key={r.provider_symbol} value={r.provider_symbol}>{r.symbol}</option>)}</optgroup>}
          </select></label>
        <span className={`${styles.from} ${styles.freshChip}`} data-stale={greyAll || undefined} data-testid="heat-age" title={fresh.title}>{frozen || fresh.text}</span>
        <span className={styles.grow} />
        <nav className={styles.seg} aria-label="Heatmap order">
          <button type="button" aria-pressed={mode === 'sector'} onClick={() => onMode('sector')}>By sector</button>
          <button type="button" aria-pressed={mode === 'move'} onClick={() => onMode('move')}>By move</button>
        </nav>
      </div>
      {universe.error && <p className={styles.notice} role="status">{universe.error}</p>}
      <div className={`${styles.heatScroll} ${styles.fillBody}`} data-frozen={Boolean(frozen) || undefined} data-testid="heatmap" data-mode={mode}>
        {!universe.items.length && (universe.status === 'LOADING' ? <div className={styles.heatSkeleton} role="status" aria-label="Loading companies">
          <span className={styles.srOnly}>Loading companies…</span>{Array.from({length: 18}, (_, i) => <i key={i} className={styles.heatSkeletonTile} />)}
        </div> : <p className={styles.empty}>{universe.status === 'DEGRADED'
          ? 'Kite quotes are not available. Reconnect the broker session in Settings. No substitute list is shown.'
          : 'No verified company list for this index. No substitute list is shown.'}</p>)}
        {groups.map(g => (
          <div key={g.name || 'all'} className={styles.sector} data-sector={g.name || undefined}>
            {g.name && <div className={styles.sectorHead} title={`${g.name}: ${g.items.length} ${g.items.length === 1 ? 'company' : 'companies'}${isNum(g.avg) ? `, equal-weighted ${signedPct(g.avg)}` : ''}`}>
              <span title={g.name}>{SECTOR_LABELS[g.name] || g.name}</span>{isNum(g.avg) && <em data-dir={dir(g.avg)}>{signedPct(g.avg)}</em>}</div>}
            {g.items.map(item => {
              const has = pricedItem(item);
              const stale = greyAll || item.quoteStatus !== 'VALID';
              return (
                <button key={item.symbol} type="button" className={styles.tile} data-stale={(has && stale) || undefined} data-missing={!has || undefined}
                  style={has ? {background: moveTint(item.dayChangePct, stale)} : undefined} onClick={() => onOpen(item.symbol)}
                  title={`${item.symbol} · ${item.sector}`}
                  aria-label={`${item.symbol} ${has ? signedPct(item.dayChangePct) : 'no quote'}, ${item.sector}${frozen ? ', frozen in the closing auction' : ''}. Open research.`}>
                  <span className={styles.tileSym}>{item.symbol}</span>
                  <LiveValue className={styles.tilePct} value={has ? item.dayChangePct : null} direction={dir(item.dayChangePct)}>{has ? signedPct(item.dayChangePct) : 'no quote'}</LiveValue>
                </button>
              );
            })}
          </div>
        ))}
      </div>
      <LearnNote on={learn}>A colour is a move, not a signal: blue up, orange down, and the sign is printed. Each sector has its own labelled group and equal-weighted move. The NIFTY 50 groups fit the panel without scrolling.</LearnNote>
    </section>
  );
}

// ── movers: rising and falling side by side as bars ───────────────────────────────────────────────────────────────
function MoverRows({rows, side, scale, onOpen}) {
  if (!rows.length) return <p className={styles.empty}>No priced companies {side === 'up' ? 'rising' : 'falling'}.</p>;
  return (
    <ol className={styles.barList}>
      {rows.map(r => (
        <li key={r.symbol}>
          <button type="button" className={styles.linkBtn} onClick={() => onOpen(r.symbol)} title={`${r.symbol} · ${r.sector}. Open research.`}>{r.symbol}</button>
          <span className={styles.barTrack} data-viz><i data-dir={dir(r.move)} style={{width: `${scale ? Math.min(100, (Math.abs(r.move) / scale) * 100) : 0}%`}} /></span>
          <span className={styles.num} data-dir={dir(r.move)}>{signedPct(r.move)}</span>
        </li>
      ))}
    </ol>
  );
}

export function MoversCard({lists, basis, onBasis, onOpen, frozen, fresh, universeName, learn}) {
  const scale = Math.max(0, ...[...lists.rising, ...lists.falling].map(r => Math.abs(r.move)));
  return (
    <section className={`${styles.card} ${styles.panel}`} aria-label="Movers" data-region="mov" data-tour="3">
      <div className={styles.cardHead}><h2>Movers · {universeName || '—'}</h2>
        <button type="button" className={styles.why} aria-label="About this card" title="Ranks priced companies by their move, not a signal. Bars share one scale; the complete symbol is always shown.">ⓘ</button>
        <span className={styles.freshChip} data-testid="card-freshness" title={fresh?.title}>{frozen || fresh?.text || 'age unknown'}</span>
      </div>
      <div className={styles.cardHead}>
        <nav className={styles.seg} aria-label="Movers basis">
          <button type="button" aria-pressed={basis === 'prev'} onClick={() => onBasis('prev')}>vs prev close</button>
          <button type="button" aria-pressed={basis === 'open'} onClick={() => onBasis('open')}>vs open</button>
        </nav>
      </div>
      {frozen && <p className={styles.from} data-stale>{frozen}</p>}
      {lists.unavailable ? <p className={styles.unavailable} data-testid="movers-unavailable">{lists.unavailable}</p> : (
        <div className={`${styles.movers} ${styles.fillBody}`} data-stale={Boolean(frozen) || undefined} data-testid="movers-bars">
          <div><h3 className={styles.h3}>Rising</h3><MoverRows rows={lists.rising} side="up" scale={scale} onOpen={onOpen} /></div>
          <div><h3 className={styles.h3}>Falling</h3><MoverRows rows={lists.falling} side="down" scale={scale} onOpen={onOpen} /></div>
        </div>
      )}
      <LearnNote on={learn}>A ranking of moves, not a signal. Bars share one scale (the biggest move shown). &quot;vs open&quot; shows the move since the open, which matters on a gap day.</LearnNote>
    </section>
  );
}

// ── from the desk: your day as KPI tiles, needs you as count chips ───────────────────────────────────────────────
export function DeskCard({desk, yourDay, openRisk, learn, why, onWhy}) {
  const unavailable = v => String(v).startsWith(UNAVAILABLE) || undefined;
  return (
    <section className={`${styles.card} ${styles.panel}`} aria-label="From the desk" data-region="desk" data-tour="4">
      <div className={styles.cardHead}><h2>From the desk</h2><span className={styles.from}>summary; decisions happen on the desk</span></div>
      <div className={styles.fillBody}>
        <h3 className={styles.h3}>Your day <Why id="day2" label="Your day" text="From your Trade Tracker (Kite fills). Realised net is after charges; open is gross." open={why === 'day2'} onToggle={onWhy} />
          {isNum(yourDay.trades) && <span className={styles.h3Note}>{yourDay.trades} closed {yourDay.trades === 1 ? 'trade' : 'trades'}</span>}</h3>
        <div className={styles.statTiles} data-testid="your-day-tiles">
          <div className={styles.stat}><small>Realised net</small>
            <b className={styles.num} data-dir={yourDay.tone} data-unavailable={unavailable(yourDay.main)} data-loading={yourDay.loading || undefined} title={yourDay.main}>{yourDay.main}</b></div>
          <div className={styles.stat}><small>Open (gross)</small>
            <b className={styles.num} data-dir={dir(yourDay.open)} data-unavailable={yourDay.openText === UNAVAILABLE || undefined} data-loading={yourDay.loading || undefined}>{yourDay.loading ? LOADING : yourDay.openText ?? '—'}</b></div>
        </div>
        {(yourDay.loading || String(yourDay.main).startsWith(UNAVAILABLE)) && <p className={styles.reason}>{yourDay.sub}</p>}
        {yourDay.contractItems?.length ? <details className={styles.contractDetails} data-testid="dashboard-pnl-contract">
          <summary>Closed-leg P&amp;L details ({yourDay.contractItems.length})</summary>
          {yourDay.contractItems.map((item, index) => <PnlContractFigures key={item.id || index} items={item} testid="pnl-contract" />)}
        </details> : null}
        <div className={styles.budget}>
          <span className={styles.kpiHead}>Open risk at the stops <Why id="budget" label="Open risk at the stops" text="The loss if every open stop fills, measured from entry, charges and slippage included (T-400). A fact: nothing is blocked. UNAVAILABLE while any open position has no stop." open={why === 'budget'} onToggle={onWhy} /></span>
          <p className={styles.budgetText} data-unavailable={openRisk.main === UNAVAILABLE || undefined} data-loading={openRisk.loading || undefined} data-testid="open-risk">
            {openRisk.main === UNAVAILABLE || openRisk.loading ? `${openRisk.main} · ${openRisk.reason}` : openRisk.main}
            <small> · {openRisk.sub ? `${openRisk.sub} · ` : ''}{openRisk.note}</small></p>
        </div>
        <h3 className={styles.h3}>Needs you</h3>
        {desk.available ? (
          <>
            <div className={styles.chips} data-testid="needs-chips">
              <a className={styles.chip} href="/orchestrator" data-tone={desk.critical ? 'critical' : undefined}><b className={styles.num}>{desk.critical}</b> critical</a>
              <a className={styles.chip} href="/orchestrator" data-tone={desk.toDecide ? 'decide' : undefined}><b className={styles.num}>{desk.toDecide}</b> to decide</a>
              {isNum(desk.active) && <span className={styles.chip}><b className={styles.num}>{desk.active}</b> active</span>}
              {isNum(desk.waiting) && <span className={styles.chip}><b className={styles.num}>{desk.waiting}</b> waiting</span>}
            </div>
            {(desk.criticalNames.length > 0 || desk.acksNote) && <p className={styles.reason}>
              {desk.criticalNames.length ? <span data-tone="critical">{desk.criticalNames.slice(0, 2).join(', ')}</span> : null}
              {desk.acksNote ? <small> · {desk.acksNote}</small> : null}</p>}
          </>
        ) : desk.loading ? <p className={styles.loading} data-testid="needs-chips" role="status">{LOADING} · {desk.reason}</p>
          : <p className={styles.unavailable} data-testid="needs-chips">{UNAVAILABLE} · {desk.reason}</p>}
        {desk.available && desk.top.length > 0 && (
          <table className={styles.table}>
            <caption className={styles.caption}>To approve · {desk.topLabel}</caption>
            <thead><tr><th scope="col">Idea</th><th scope="col">Premium now vs entry</th><th scope="col">State</th></tr></thead>
            <tbody>{desk.top.map(t => (
              <tr key={t.key}><th scope="row" className={styles.wrapCell}>{t.name}</th><td className={styles.wrapCell}>{t.facts.text}</td>
                <td>{t.facts.chase ? <span className={styles.tag} data-tone="action" title={`Ask above entry by more than the risk gate's limit${isNum(t.facts.limit) ? ` (${t.facts.limit}%)` : ''}`}>CHASE</span>
                  : <span className={styles.tag} data-tone="decide">DECIDE</span>}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
      <a className={`${styles.btn} ${styles.primary}`} href="/orchestrator">Open the desk</a>
      <LearnNote on={learn}>Approve and Reject live only on the desk. CHASE means the live premium is further above the entry than risk.yaml allows.</LearnNote>
    </section>
  );
}

// ── sectors: a diverging bar per sector (equal-weighted average move of its priced companies) ────────────────────
const SECTOR_LABELS = {
  'Financial Services': 'Financials', 'Information Technology': 'Technology',
  'Oil Gas & Consumable Fuels': 'Oil & gas', 'Fast Moving Consumer Goods': 'FMCG',
  'Automobile and Auto Components': 'Autos', 'Telecommunication': 'Telecom',
  'Healthcare': 'Health', 'Construction': 'Building', 'Consumer Durables': 'Durables', 'Construction Materials': 'Materials', 'Metals & Mining': 'Metals',
};

export function SectorsCard({sectors, frozen, fresh, universeName, learn, why, onWhy, whyText}) {
  const scale = Math.max(0, ...sectors.map(s => Math.abs(s.avg)));
  const best = sectors[0], worst = sectors.length > 1 ? sectors[sectors.length - 1] : null;
  return (
    <section className={`${styles.card} ${styles.panel}`} aria-label="Sectors" data-region="sec">
      <div className={styles.cardHead}><h2>Sectors · {universeName || 'Index'}</h2>
        <Why id="sectors" label="Sectors" text={whyText} open={why === 'sectors'} onToggle={onWhy} />
        <span className={styles.freshChip} data-testid="card-freshness" title={fresh?.title}>{frozen || fresh?.text || 'age unknown'}</span>
        <span className={styles.from} title="Equal-weighted average move of the priced companies in each sector; n = companies priced">avg % · n</span></div>
      {frozen && <p className={styles.from} data-stale>{frozen}</p>}
      {!sectors.length ? <p className={styles.empty}>Needs company quotes.</p> : (
        <ol className={`${styles.sectorBars} ${styles.fillBody}`} data-stale={Boolean(frozen) || undefined} data-testid="sector-bars" style={{'--sector-rows': Math.max(1, Math.ceil(sectors.length / 2))}}
          aria-label={`Best ${best.name} ${signedPct(best.avg)}${worst ? `, worst ${worst.name} ${signedPct(worst.avg)}` : ''}`}>
          {sectors.map(s => {
            const w = scale ? Math.min(50, (Math.abs(s.avg) / scale) * 50) : 0;
            return (
              <li key={s.name} title={`${s.name}: ${signedPct(s.avg)} across ${s.count} priced ${s.count === 1 ? 'company' : 'companies'}`}>
                <span className={styles.secName} title={s.name}>{SECTOR_LABELS[s.name] || s.name}</span>
                <span className={styles.divTrack} data-viz><i data-dir={dir(s.avg)} style={s.avg >= 0 ? {left: '50%', width: `${w}%`} : {right: '50%', width: `${w}%`}} /></span>
                <span className={styles.num} data-dir={dir(s.avg)}>{signedPct(s.avg)}</span>
                <small className={styles.num}>{s.count}</small>
              </li>
            );
          })}
        </ol>
      )}
      <LearnNote on={learn}>One breadth figure for the whole app, always with how many companies were quoted. &quot;By index points contributed&quot; needs free-float weights, which no source provides today.</LearnNote>
    </section>
  );
}
