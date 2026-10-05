'use client';

import {
  DASH, LEVELS_LABEL, PERSONAL_LABEL, contractParts, displayNameOf, fmtPct, fmtPrice, fmtRupees, fmtTime, isNum, ladder, levelRows,
  eventLabel, sizingOf, sortedEvents, statusTone, toneOf, verdictOf,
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
  const advice = verdictOf(p);
  const sizing = sizingOf(p);
  const titleId = `pos-${String(p.id ?? p.tradingsymbol ?? '').replace(/[^\w-]/g, '_')}`;

  return <article className={styles.card} aria-labelledby={titleId}>
    <div className={styles.cardHead}>
      <span className={styles.badge}>{PERSONAL_LABEL}</span>
      <strong id={titleId} className={styles.symbol}>{p.tradingsymbol ? (p.name || displayNameOf(p)) : DASH}</strong>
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
      <div><dt>Open P&amp;L ₹</dt><dd data-tone={toneOf(p.pnl)}>{fmtRupees(p.pnl)}</dd></div>
      <div><dt>P&amp;L %</dt><dd data-tone={toneOf(p.pnl_pct)}>{fmtPct(p.pnl_pct)}</dd></div>
    </dl>

    {advice ? <div className={styles.advice} data-tone={advice.tone} role="status"
      title={`${LEVELS_LABEL}. Computed by the Trade Tracker from the technical stop, trail and targets only; no order is placed.`}>
      <span className={styles.adviceAction}>{advice.action}</span>
      <span>{advice.headline}</span>
    </div> : null}

    {p.levels ? <div className={styles.levelsBox}>
      <div className={styles.levelsTitle}>
        MIA rule levels <span className={styles.source}>· decision support, not advice</span>
        {lv.method || lv.config_version ? <span className={styles.info} tabIndex={0}
          title={`Method: ${lv.method || DASH}${lv.config_version ? `
Config version: ${lv.config_version}` : ''}`}>ⓘ</span> : null}
      </div>
      <dl className={styles.levels} aria-label={LEVELS_LABEL}>
        {rows.map(r => <div key={r.key} data-key={r.key}>
          <dt>{r.label === 'Trailing stop' ? 'Trail' : r.label}</dt>
          <dd>{fmtPrice(r.value)}</dd>
          <small>{r.distance ? fmtPct(r.distance.pct) : DASH}</small>
        </div>)}
        {isNum(lv.underlying_invalidation) ? <div data-key="inv" title="Underlying (index) level that invalidates the trade">
          <dt>{p.underlying || 'Spot'} inval.</dt><dd>{fmtPrice(lv.underlying_invalidation)}</dd><small>&nbsp;</small></div> : null}
      </dl>
    </div> : <p className={styles.empty}>No MIA rule levels yet for this position ({DASH}).</p>}

    {bar ? <div className={styles.ladder} role="img"
      aria-label={`LTP ${fmtPrice(p.ltp)} on the stop to target range: ${bar.marks.map(m => `${m.label} ${fmtPrice(m.value)}`).join(', ')}`}>
      <div className={styles.track} />
      {bar.marks.map(m => <div key={m.key} className={styles.mark} data-key={m.key} style={{ left: `${m.pct}%` }}><span>{m.label}</span></div>)}
      {bar.ltpPct != null ? <div className={styles.ltp} style={{ left: `${bar.ltpPct}%` }} title={`LTP ${fmtPrice(p.ltp)}`} /> : null}
    </div> : null}

    <dl className={styles.riskRow} data-ok={sizing?.flag ? 'false' : undefined}
      title="Sizing information from the Trade Tracker: the per-trade budget (risk.yaml) against the risk at the rule stop. It is never a stop or an exit instruction.">
      <div><dt>Risk at rule stop</dt><dd>{fmtRupees(sizing?.riskAtStop, { signed: false })}</dd></div>
      <div><dt>Per-trade budget</dt><dd>{fmtRupees(sizing?.budget, { signed: false })}</dd></div>
      <div><dt>Lots that fit</dt><dd>{isNum(sizing?.lotsThatFit) ? sizing.lotsThatFit : DASH}</dd></div>
      <div><dt>Size</dt><dd>{sizing?.text || (sizing && isNum(sizing.lotsThatFit) ? 'within budget' : DASH)}</dd></div>
      <div><dt>Reward:risk T1</dt><dd>{isNum(risk.reward_risk_t1) ? Number(risk.reward_risk_t1).toFixed(2) : DASH}</dd></div>
    </dl>

    {events.length ? <ol className={styles.events} aria-label="Latest events, newest first">
      {events.map((e, i) => <li key={`${e.at}-${e.type}-${i}`}>
        <time dateTime={e.at || undefined}>{fmtTime(e.at)}</time>
        <b>{eventLabel(e)}{isNum(e.price) ? ` @ ${fmtPrice(e.price)}` : ''}</b>
        <span title={e.message || ''}>{e.message || ''}</span>
      </li>)}
    </ol> : <p className={styles.source}>No tracker events yet.</p>}

    <div className={styles.cardFoot}>
      <button type="button" className={styles.button} onClick={onSync} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button>
      <span className={styles.source}>Tracked automatically; alerts follow the Tracker&apos;s rules.</span>
    </div>
  </article>;
}
