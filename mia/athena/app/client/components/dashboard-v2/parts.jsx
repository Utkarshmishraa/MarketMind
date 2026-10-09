'use client';
// T-395 Dashboard v2 presentational parts. Props in, markup out: no fetching, no clock (tested with static rendering).
import Link from 'next/link';
import styles from './DashboardV2.module.css';
import {
  UNAVAILABLE, dir, fromOpen, indexName, isNum, price, rupees, signedPct, signedPts,
} from './model';
import {GLOSSARY, TOUR} from './teaching';

// ── teaching ────────────────────────────────────────────────────────────────────────────────────────────────────
export function Why({id, label, text, open, onToggle}) {
  return (
    <span className={styles.whyWrap}>
      <button type="button" className={styles.why} aria-expanded={open} aria-controls={`why-${id}`} aria-label={`Why: ${label}`}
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
export function TopBar({phaseText, phaseTone, kiteAge, learn, onLearn, onTour, onGlossary, readiness, phoneReadOnly}) {
  return (
    <header className={styles.top}>
      <h1 className={styles.title}>Dashboard</h1>
      <span className={styles.pill} data-tone={phaseTone} data-testid="phase-pill">{phaseText}</span>
      <span className={styles.pill} data-tone={kiteAge.stale ? 'action' : kiteAge.closed ? 'info' : 'ok'} data-testid="kite-age">
        Kite indices · {kiteAge.text}</span>
      {readiness && <ReadinessLine line={readiness} />}
      {phoneReadOnly && <span className={`${styles.pill} ${styles.phoneOnly}`} data-tone="decide">Read-only (phone)</span>}
      <span className={styles.grow} />
      <button type="button" className={styles.btn} aria-pressed={learn} onClick={onLearn}>Learn {learn ? 'ON' : 'OFF'}</button>
      <button type="button" className={styles.btn} onClick={onGlossary}>Glossary</button>
      <button type="button" className={`${styles.btn} ${styles.desktopOnly}`} onClick={onTour}>Tour</button>
      <a className={`${styles.btn} ${styles.ghost}`} href="?dash=v1" title="Return to the current dashboard (remembered in this browser)">Current dashboard</a>
    </header>
  );
}

export function ReadinessLine({line}) {
  return (
    <Link href="/session" className={styles.pill} data-tone={line.tone} data-testid="readiness">
      {line.text} → Session and checks
    </Link>
  );
}

// ── KPI line ────────────────────────────────────────────────────────────────────────────────────────────────────
export function KpiLine({kpis, why, onWhy}) {
  return (
    <div className={styles.kpis} role="group" aria-label="The market in one line">
      {kpis.map(k => (
        <div key={k.id} className={styles.kpi} data-kpi={k.id} data-stale={k.stale || undefined}>
          <span className={styles.kpiHead}>{k.href ? <Link href={k.href}>{k.label}</Link> : k.label}
            <Why id={k.id} label={k.label} text={k.why} open={why === k.id} onToggle={onWhy} /></span>
          <b className={styles.num} data-dir={k.tone} data-unavailable={String(k.main).startsWith(UNAVAILABLE) || undefined}>{k.main}</b>
          <small>{k.sub}</small>
        </div>
      ))}
    </div>
  );
}

// ── pre-open card: market facts only (gap, VIX, events); readiness is one line owned by Session control ─────────
export function PreOpenCard({phaseId, gaps, vix, events, prevRanges, learn}) {
  return (
    <section className={styles.card} aria-label="Before you trade" data-region="pre">
      <div className={styles.cardHead}><h2>{phaseId === 'OPENING' ? 'The open' : 'Pre-open · before you trade'}</h2>
        <span className={styles.from}>market facts only</span></div>
      <dl className={styles.kv}>
        {gaps.map(g => <div key={g.symbol}><dt>Gap {g.name} (open vs previous close)</dt>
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

// ── indices ─────────────────────────────────────────────────────────────────────────────────────────────────────
export function RangeBar({low, high, last, previous, open}) {
  const ok = [low, high, last].every(isNum) && Number(high) > Number(low);
  if (!ok) return <span className={styles.range} aria-label="Day range unavailable" />;
  const pos = v => `${Math.min(100, Math.max(0, ((Number(v) - Number(low)) / (Number(high) - Number(low))) * 100))}%`;
  const inside = v => isNum(v) && Number(v) >= Number(low) && Number(v) <= Number(high);
  return (
    <span className={styles.range} role="img"
      aria-label={`Day range ${price(low)} to ${price(high)}, last ${price(last)}${isNum(open) ? `, open ${price(open)}` : ''}${isNum(previous) ? `, previous close ${price(previous)}` : ''}`}>
      {inside(previous) && <i className={styles.markPrev} style={{left: pos(previous)}} />}
      {inside(open) && <i className={styles.markOpen} style={{left: pos(open)}} data-testid="open-marker" />}
      <b style={{left: pos(last)}} />
    </span>
  );
}

export function IndicesCard({rows, vix, phase, fresh, selected, selectable, onSelect, frozen, learn, rowAge}) {
  return (
    <section className={styles.card} aria-label="Indices" data-region="idx" data-tour="2">
      <div className={styles.cardHead}><h2>Indices</h2>
        <span className={styles.from} data-stale={fresh.stale || undefined}>{frozen ? `${frozen} · ` : ''}{fresh.text}</span></div>
      {!rows.length ? <p className={styles.empty}>{fresh.error || 'Loading index levels…'}</p> : (
        <div className={styles.scrollX}>
          <table className={styles.table} data-stale={fresh.stale || Boolean(frozen) || undefined}>
            <thead><tr><th scope="col">Index</th><th scope="col" className={styles.n}>Last</th><th scope="col" className={styles.n}>Chg</th>
              <th scope="col" className={styles.n}>Chg %</th><th scope="col" className={`${styles.n} ${styles.fromOpenCol}`}>From open</th>
              <th scope="col" className={styles.optCol}>Day range</th></tr></thead>
            <tbody>
              {rows.map(row => {
                const can = Boolean(row.provider) && selectable.has(row.provider);
                const fo = fromOpen(row, phase);
                return (
                  <tr key={row.symbol} data-active={(can && row.provider === selected) || undefined}>
                    <th scope="row">{can
                      ? <button type="button" className={styles.linkBtn} aria-pressed={row.provider === selected} onClick={() => onSelect(row.provider)}>{indexName(row)}</button>
                      : <span>{indexName(row)}</span>}</th>
                    <td className={styles.n}>{price(row.last)}<small className={styles.phoneAge}>{rowAge(row)}</small></td>
                    <td className={styles.n} data-dir={dir(row.change)}>{signedPts(row.change)}</td>
                    <td className={styles.n} data-dir={dir(row.percent_change)}>{signedPct(row.percent_change)}</td>
                    <td className={`${styles.n} ${styles.fromOpenCol}`} data-dir={fo ? dir(fo.pts) : undefined}>{fo ? `${signedPts(fo.pts)} (${signedPct(fo.pct)})` : '—'}</td>
                    <td className={styles.optCol}><RangeBar low={row.low} high={row.high} last={row.last} previous={row.previous_close} open={row.open} /></td>
                  </tr>
                );
              })}
              <tr>
                <th scope="row"><span>INDIA VIX</span></th>
                <td className={styles.n}>{vix.main}</td>
                <td className={styles.n} colSpan={2}>{vix.preopen ? 'previous close' : signedPct(vix.change)}</td>
                <td className={styles.optCol} colSpan={2}><small>context only (D-005)</small></td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
      <LearnNote on={learn}>Click an index to load its companies in the heatmap. The bar marks the previous close (grey), the open (outline) and the last price (solid) inside today&apos;s low-high.</LearnNote>
    </section>
  );
}

// ── heatmap band (a ranked tile table, not a chart) ────────────────────────────────────────────────────────────
function tileStyle(move, stale) {
  if (!isNum(move)) return undefined;
  const a = Math.min(1, Math.abs(Number(move)) / 2);
  const alpha = ((0.15 + a * 0.55) * (stale ? 0.45 : 1)).toFixed(2);
  return {background: Number(move) >= 0 ? `rgba(121,184,255,${alpha})` : `rgba(240,136,62,${alpha})`};
}
const pricedItem = i => isNum(i.dayChangePct) && i.quoteStatus !== 'MISSING';

export function HeatBand({universe, groups, mode, onMode, choices, more, selected, onSelect, onOpen, frozen, fresh, learn}) {
  const greyAll = Boolean(frozen) || fresh.stale;
  return (
    <section className={`${styles.card} ${styles.heat}`} aria-label={`${universe.name || 'Index'} companies, price move only`} data-region="heat" data-tour="2">
      <div className={styles.cardHead}>
        <h2>{universe.name || 'Index'} companies · price move only, not a recommendation</h2>
        <span className={styles.grow} />
        <nav className={styles.seg} aria-label="Heatmap index">
          {choices.map(c => <button key={c.value} type="button" aria-pressed={c.value === selected} onClick={() => onSelect(c.value)}>{c.label}</button>)}
        </nav>
        {more.length > 0 && (
          <select className={styles.select} aria-label="Choose another index" value={choices.some(c => c.value === selected) ? '' : selected}
            onChange={e => e.target.value && onSelect(e.target.value)}>
            <option value="">More indices</option>
            {more.map(r => <option key={r.provider_symbol} value={r.provider_symbol}>{r.symbol}</option>)}
          </select>
        )}
        <nav className={styles.seg} aria-label="Heatmap order">
          <button type="button" aria-pressed={mode === 'sector'} onClick={() => onMode('sector')}>By sector</button>
          <button type="button" aria-pressed={mode === 'move'} onClick={() => onMode('move')}>By move</button>
        </nav>
      </div>
      <p className={styles.from} data-stale={greyAll || undefined} data-testid="heat-age">{frozen || fresh.text}</p>
      {universe.error && <p className={styles.notice} role="status">{universe.error}</p>}
      <div className={styles.heatScroll} data-frozen={Boolean(frozen) || undefined}>
        {!universe.items.length && <p className={styles.empty}>{universe.status === 'LOADING' ? 'Loading companies…'
          : universe.status === 'DEGRADED' ? 'Kite quotes are not available. Reconnect the broker session in Settings. No substitute list is shown.'
            : 'No verified company list for this index. No substitute list is shown.'}</p>}
        {groups.map(g => (
          <div key={g.name || 'all'} className={styles.sector}>
            {g.name && <div className={styles.sectorHead}><span>{g.name}</span><small>{g.items.length}</small>
              {isNum(g.avg) && <em data-dir={dir(g.avg)}>{signedPct(g.avg)}</em>}</div>}
            <div className={styles.tiles}>{g.items.map(item => {
              const has = pricedItem(item);
              const stale = greyAll || item.quoteStatus !== 'VALID';
              return (
                <button key={item.symbol} type="button" className={styles.tile} data-stale={(has && stale) || undefined} data-missing={!has || undefined}
                  style={has ? tileStyle(item.dayChangePct, stale) : undefined} onClick={() => onOpen(item.symbol)}
                  aria-label={`${item.symbol} ${has ? signedPct(item.dayChangePct) : 'no quote'}, ${item.sector}${frozen ? ', frozen in the closing auction' : ''}. Open research.`}>
                  <span className={styles.tileSym}>{item.symbol}</span>
                  <span className={styles.tilePct}>{has ? signedPct(item.dayChangePct) : 'no quote'}</span>
                </button>
              );
            })}</div>
          </div>
        ))}
      </div>
      <LearnNote on={learn}>A colour is a move, not a signal: blue up, orange down, and the sign is printed. The band is 28% of the screen and scrolls inside.</LearnNote>
    </section>
  );
}

// ── movers ──────────────────────────────────────────────────────────────────────────────────────────────────────
export function MoversCard({lists, basis, onBasis, side, onSide, onOpen, frozen, universeName, learn}) {
  const rows = side === 'up' ? lists.rising : lists.falling;
  return (
    <section className={styles.card} aria-label="Movers" data-region="mov" data-tour="3">
      <div className={styles.cardHead}><h2>Movers · {universeName || '—'}</h2><span className={styles.grow} />
        <nav className={styles.seg} aria-label="Movers side">
          <button type="button" aria-pressed={side === 'up'} onClick={() => onSide('up')}>Rising</button>
          <button type="button" aria-pressed={side === 'down'} onClick={() => onSide('down')}>Falling</button>
        </nav>
        <nav className={styles.seg} aria-label="Movers basis">
          <button type="button" aria-pressed={basis === 'prev'} onClick={() => onBasis('prev')}>vs prev close</button>
          <button type="button" aria-pressed={basis === 'open'} onClick={() => onBasis('open')}>vs open</button>
        </nav>
      </div>
      {frozen && <p className={styles.from} data-stale>{frozen}</p>}
      {lists.unavailable ? <p className={styles.unavailable} data-testid="movers-unavailable">{lists.unavailable}</p> : (
        <table className={styles.table} data-stale={Boolean(frozen) || undefined}>
          <thead><tr><th scope="col">Symbol</th><th scope="col" className={styles.n}>{basis === 'open' ? 'vs open' : 'Chg %'}</th><th scope="col">Sector</th></tr></thead>
          <tbody>{rows.length ? rows.map(r => (
            <tr key={r.symbol}><th scope="row"><button type="button" className={styles.linkBtn} onClick={() => onOpen(r.symbol)}>{r.symbol}</button></th>
              <td className={styles.n} data-dir={dir(r.move)}>{signedPct(r.move)}</td><td>{r.sector}</td></tr>
          )) : <tr><td colSpan={3} className={styles.empty}>No priced companies {side === 'up' ? 'rising' : 'falling'}.</td></tr>}</tbody>
        </table>
      )}
      <LearnNote on={learn}>A ranking of moves, not a signal. &quot;vs open&quot; shows the move since the open, which matters on a gap day.</LearnNote>
    </section>
  );
}

// ── from the desk ───────────────────────────────────────────────────────────────────────────────────────────────
export function DeskCard({desk, yourDay, budget, learn, why, onWhy}) {
  return (
    <section className={styles.card} aria-label="From the desk" data-region="desk" data-tour="4">
      <div className={styles.cardHead}><h2>From the desk</h2><span className={styles.from}>summary; decisions happen on the desk</span></div>
      <dl className={styles.kv}>
        <div><dt>Your day <Why id="day2" label="Your day" text="From your Trade Tracker (Kite fills). Realised net is after charges; open is gross." open={why === 'day2'} onToggle={onWhy} /></dt>
          <dd data-dir={yourDay.tone} data-unavailable={String(yourDay.main).startsWith(UNAVAILABLE) || undefined}>{yourDay.main} <small>{yourDay.sub}</small></dd></div>
        <div className={styles.wide}><dt>Daily budget used <Why id="budget" label="Daily budget used" text="Realised net loss + the loss if every stop fills, measured from entry, charges included (T-400). ADVISORY (D-006): nothing is blocked. UNAVAILABLE while any open position has no stop." open={why === 'budget'} onToggle={onWhy} /></dt>
          <dd data-unavailable={budget.main === UNAVAILABLE || undefined} data-testid="daily-budget">
            {budget.main === UNAVAILABLE ? `${UNAVAILABLE} · ${budget.reason}` : <>{budget.main} <small>{budget.sub}</small></>}
            <small> · daily budget {budget.limitText}{isNum(budget.oneR) ? ` · 1 account R = ${rupees(budget.oneR)}` : ''}{budget.confirmed === false ? ' · risk percent not confirmed' : ''} · {budget.advisory}</small></dd></div>
        <div className={styles.wide}><dt>Needs you</dt>
          {desk.available ? <dd>
            <span data-tone={desk.critical ? 'critical' : undefined}>{desk.critical} critical{desk.criticalNames.length ? ` (${desk.criticalNames.slice(0, 2).join(', ')})` : ''}</span>
            {' · '}{desk.toDecide} to decide{desk.acksNote ? <small> · {desk.acksNote}</small> : null}</dd>
            : <dd data-unavailable>{UNAVAILABLE} · {desk.reason}</dd>}</div>
      </dl>
      {desk.available && desk.top.length > 0 && (
        <table className={styles.table}>
          <caption className={styles.caption}>To approve · {desk.topLabel}</caption>
          <thead><tr><th scope="col">Idea</th><th scope="col">Premium now vs entry</th><th scope="col">State</th></tr></thead>
          <tbody>{desk.top.map(t => (
            <tr key={t.key}><th scope="row">{t.name}</th><td className={styles.n}>{t.facts.text}</td>
              <td>{t.facts.chase ? <span className={styles.tag} data-tone="action" title={`Ask above entry by more than the risk gate's limit${isNum(t.facts.limit) ? ` (${t.facts.limit}%)` : ''}`}>CHASE</span>
                : <span className={styles.tag} data-tone="decide">DECIDE</span>}</td></tr>
          ))}</tbody>
        </table>
      )}
      <a className={`${styles.btn} ${styles.primary}`} href="/orchestrator">Open the desk</a>
      <LearnNote on={learn}>Approve and Reject live only on the desk. CHASE means the live premium is further above the entry than risk.yaml allows.</LearnNote>
    </section>
  );
}

// ── sectors and breadth ─────────────────────────────────────────────────────────────────────────────────────────
export function SectorsCard({breadth, sectors, frozen, universeName, learn}) {
  const best = sectors[0], worst = sectors.length > 1 ? sectors[sectors.length - 1] : null;
  return (
    <section className={styles.card} aria-label="Sectors and breadth" data-region="sec">
      <div className={styles.cardHead}><h2>Sectors · breadth</h2></div>
      {frozen && <p className={styles.from} data-stale>{frozen}</p>}
      <dl className={styles.kv} data-stale={Boolean(frozen) || undefined}>
        <div><dt>Breadth ({breadth.sub})</dt><dd data-unavailable={breadth.main === UNAVAILABLE || undefined}>{breadth.main}</dd></div>
        <div><dt>Best sector</dt><dd data-dir={best ? dir(best.avg) : undefined}>{best ? `${best.name} ${signedPct(best.avg)}` : '—'}</dd></div>
        <div><dt>Worst sector</dt><dd data-dir={worst ? dir(worst.avg) : undefined}>{worst ? `${worst.name} ${signedPct(worst.avg)}` : '—'}</dd></div>
      </dl>
      <table className={styles.table} data-stale={Boolean(frozen) || undefined}>
        <caption className={styles.caption}>{universeName || 'Index'} · equal-weighted average of priced companies</caption>
        <thead><tr><th scope="col">Sector</th><th scope="col" className={styles.n}>Avg %</th><th scope="col" className={styles.n}>n</th></tr></thead>
        <tbody>{sectors.map(s => <tr key={s.name}><th scope="row">{s.name}</th><td className={styles.n} data-dir={dir(s.avg)}>{signedPct(s.avg)}</td><td className={styles.n}>{s.count}</td></tr>)}</tbody>
      </table>
      <LearnNote on={learn}>One breadth figure for the whole app, always with how many companies were quoted. &quot;By index points contributed&quot; needs free-float weights, which no source provides today.</LearnNote>
    </section>
  );
}
