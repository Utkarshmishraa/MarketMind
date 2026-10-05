'use client';

import {
  DASH, LEVELS_LABEL, PERSONAL_LABEL, contractParts, displayNameOf, fmtPct, fmtPrice, fmtRupees, fmtTime, isNum, ladder, levelRows,
  sortedEvents, statusTone, toneOf,
} from '@/lib/personal-trades';
import CopyKiteSymbol from './CopyKiteSymbol';
import styles from './PersonalTrades.module.css';

// One open personal position. Display only: no order buttons; "Sync now" asks the Tracker to re-read Kite.
export default function OpenPositionCard({ position: p, onSync, syncing }) {
  const c = contractParts(p);
  const rows = levelRows(p);
  const bar = ladder(p);
  const risk = p.risk || {};
  const events = sortedEvents(p.events).slice(0, 6);
  const lv = p.levels || {};
  const titleId = `pos-${String(p.id ?? p.tradingsymbol ?? '').replace(/[^\w-]/g, '_')}`;

  return <article className={styles.card} aria-labelledby={titleId}>
    <div className={styles.cardHead}>
      <span className={styles.badge}>{PERSONAL_LABEL}</span>
      <strong id={titleId} className={styles.symbol}>{p.tradingsymbol ? displayNameOf(p) : DASH}</strong>
      <CopyKiteSymbol symbol={p.tradingsymbol} exchange={p.exchange} />
      {p.status ? <span className={styles.chip} data-tone={statusTone(p.status)}>{String(p.status).toUpperCase()}</span> : null}
      <span className={styles.spacer} />
      <span className={styles.source} title="Source: Kite positions via the Trade Tracker">{p.exchange || ''}{p.product ? ` · ${p.product}` : ''}</span>
    </div>
    <div className={styles.contract}>
      {c.head}
      {c.bias ? <> · <span className={styles.bias} data-bias={c.bias}>{c.bias}</span></> : null}
      {c.strike ? ` · ${c.strike}` : ''}{c.expiry ? ` · exp ${c.expiry}` : ''}{c.lots ? ` · ${c.lots}` : ''}
      {p.opened_at ? <span className={styles.source}> · opened {fmtTime(p.opened_at)} IST</span> : null}
    </div>

    <dl className={styles.stats} title="Source: Kite positions (avg price) and Kite LTP, via the Trade Tracker">
      <div><dt>Avg price</dt><dd>{fmtPrice(p.avg_price)}</dd></div>
      <div><dt>LTP</dt><dd>{fmtPrice(p.ltp)}</dd></div>
      <div><dt>P&amp;L ₹</dt><dd data-tone={toneOf(p.pnl)}>{fmtRupees(p.pnl)}</dd></div>
      <div><dt>P&amp;L %</dt><dd data-tone={toneOf(p.pnl_pct)}>{fmtPct(p.pnl_pct)}</dd></div>
    </dl>

    <div className={styles.levelsTitle}>
      {LEVELS_LABEL}{lv.method ? ` · ${lv.method}` : ''}{lv.config_version ? ` · ${lv.config_version}` : ''}
    </div>
    {p.levels ? <ul className={styles.levels} aria-label={LEVELS_LABEL}>
      {rows.map(r => <li key={r.key}>
        <b>{r.label}</b>{fmtPrice(r.value)}
        <small>{r.distance ? `${r.distance.pts >= 0 ? '+' : '−'}${Math.abs(r.distance.pts).toFixed(2)} (${fmtPct(r.distance.pct)})` : DASH}</small>
      </li>)}
      {isNum(lv.underlying_invalidation) ? <li><b>Underlying invalidation</b>{fmtPrice(lv.underlying_invalidation)}</li> : null}
    </ul> : <p className={styles.empty}>No MIA rule levels yet for this position ({DASH}).</p>}

    {bar ? <div className={styles.ladder} role="img"
      aria-label={`LTP ${fmtPrice(p.ltp)} on the stop to target range: ${bar.marks.map(m => `${m.label} ${fmtPrice(m.value)}`).join(', ')}`}>
      <div className={styles.track} />
      {bar.marks.map(m => <div key={m.key} className={styles.mark} data-key={m.key} style={{ left: `${m.pct}%` }}><span>{m.label}</span></div>)}
      {bar.ltpPct != null ? <div className={styles.ltp} style={{ left: `${bar.ltpPct}%` }} title={`LTP ${fmtPrice(p.ltp)}`} /> : null}
    </div> : null}

    <p className={styles.risk} data-ok={risk.within_limit === false ? 'false' : undefined}
      title="Source: Trade Tracker risk check against MIA's per-trade limit">
      {fmtRupees(risk.rupees_to_stop, { signed: false })} to stop for this position · per-trade limit {fmtRupees(risk.per_trade_limit, { signed: false })}
      {risk.within_limit === false ? ' · above limit' : risk.within_limit === true ? ' · within limit' : ''}
      {isNum(risk.reward_risk_t1) ? ` · reward:risk to T1 ${Number(risk.reward_risk_t1).toFixed(2)}` : ''}
    </p>

    {events.length ? <ol className={styles.events} aria-label="Latest events, newest first">
      {events.map((e, i) => <li key={`${e.at}-${e.type}-${i}`}>
        <time dateTime={e.at || undefined}>{fmtTime(e.at)}</time>
        <b>{e.type || DASH}{isNum(e.price) ? ` @ ${fmtPrice(e.price)}` : ''}</b>
        <span title={e.message || ''}>{e.message || ''}</span>
      </li>)}
    </ol> : <p className={styles.source}>No tracker events yet.</p>}

    <div className={styles.cardFoot}>
      <button type="button" className={styles.button} onClick={onSync} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button>
      <span className={styles.source}>Tracked automatically; alerts follow the Tracker&apos;s rules.</span>
    </div>
  </article>;
}
