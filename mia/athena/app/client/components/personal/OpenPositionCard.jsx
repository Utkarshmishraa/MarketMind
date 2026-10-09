'use client';

import {
  DASH, LEVELS_LABEL, contractParts, fmtPct, fmtPrice, fmtRupees, fmtTime, isNum, ladder, levelRows,
  eventLabel, oneRLine, rMultipleNowLine, riskNowLine, sizingOf, sortedEvents, statusTone, timeFactsLines, toneOf, verdictOf,
} from '@/lib/personal-trades';
import CopyKiteSymbol from './CopyKiteSymbol';
import SetStopForm from './SetStopForm';
import styles from './PersonalTrades.module.css';

// The detail strip of one open personal position (shown when its blotter row is expanded). Display only: no order
// buttons; "Sync now" asks the Tracker to re-read Kite. Everything the old 400 px card showed is here.
export default function PositionDetail({ position: p, onSync, syncing }) {
  const c = contractParts(p);
  const rows = levelRows(p);
  const bar = ladder(p);
  const risk = p.risk || {};
  const events = sortedEvents(p.events).slice(0, 6);
  const lv = p.levels || {};
  const advice = verdictOf(p);
  const sizing = sizingOf(p);
  const riskNow = riskNowLine(p);
  const rNow = rMultipleNowLine(p);
  const times = timeFactsLines(p);

  return <div className={styles.detail}>
    <div className={styles.detailHead}>
      {p.status ? <span className={styles.chip} data-tone={statusTone(p.status)}>{String(p.status).toUpperCase()}</span> : null}
      <span className={styles.contract}>
        {c.head}
        {c.bias ? <> · <span className={styles.bias} data-bias={c.bias}>{c.bias}</span></> : null}
        {c.strike ? ` · ${c.strike}` : ''}{c.expiry ? ` · exp ${c.expiry}` : ''}{c.lots ? ` · ${c.lots}` : ''}
        {p.opened_at ? <span className={styles.source}> · opened {fmtTime(p.opened_at)} IST</span> : null}
      </span>
      <CopyKiteSymbol symbol={p.tradingsymbol} exchange={p.exchange} />
      <span className={styles.spacer} />
      <span className={styles.source} title="Source: Kite positions via the Trade Tracker">{p.exchange || ''}{p.product ? ` · ${p.product}` : ''}</span>
    </div>

    <dl className={styles.inline} title="Source: Kite positions (avg price) and Kite LTP, via the Trade Tracker">
      <div><dt>Avg price</dt><dd>{fmtPrice(p.avg_price)}</dd></div>
      <div><dt>LTP</dt><dd>{fmtPrice(p.ltp)}</dd></div>
      <div><dt>Open P&amp;L ₹</dt><dd data-contract-field="gross_since_entry" data-tone={toneOf(p.gross_since_entry)} title={p.gross_since_entry_basis || p.gross_since_entry_reason || undefined}>{fmtRupees(p.gross_since_entry)}</dd></div>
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

    <SetStopForm position={p} onSaved={onSync} />

    {bar ? <div className={styles.ladder} role="img"
      aria-label={`LTP ${fmtPrice(p.ltp)} on the stop to target range: ${bar.marks.map(m => `${m.label} ${fmtPrice(m.value)}`).join(', ')}`}>
      <div className={styles.track} />
      {bar.marks.map(m => <div key={m.key} className={styles.mark} data-key={m.key} style={{ left: `${m.pct}%` }}><span>{m.label}</span></div>)}
      {bar.ltpPct != null ? <div className={styles.ltp} style={{ left: `${bar.ltpPct}%` }} title={`LTP ${fmtPrice(p.ltp)}`} /> : null}
    </div> : null}

    {/* T-400 design 9.2: the Tracker's risk at the CURRENT stop (from the average entry, all charges and slippage,
        review M1), the R-multiple now and the time facts. "R" alone is 1R; "R-multiple" is of the trade's own risk. */}
    <ul className={styles.riskNow} aria-label="Risk now" data-testid="risk-now">
      <li data-unknown={riskNow.unknown || undefined} title={riskNow.title}>{riskNow.text}</li>
      {rNow ? <li title={rNow.title}>{rNow.text}</li> : null}
      {times.map(line => <li key={line}>{line}</li>)}
    </ul>

    <dl className={styles.riskRow} data-ok={sizing?.flag ? 'false' : undefined}
      title={`Sizing information from the Trade Tracker: ${sizing?.budgetLabel || '1R (Kite start-of-day cash x your risk_pct)'} against the risk at the rule stop. It is never a stop or an exit instruction.`}>
      <div title="T-513 (D-03): the Tracker's sizing.risk_at_stop: all lots from the average entry to the stop recorded at ENTRY, before charges; an entry-size check. The risk at the CURRENT stop, charges included, is the 'Risk at stop' line above (risk_now)."><dt>Entry-size risk (entry stop, gross)</dt><dd>{fmtRupees(sizing?.riskAtStop, { signed: false })}</dd></div>
      <div><dt>Risk per trade</dt><dd data-testid="one-r">{oneRLine(sizing)}</dd></div>
      <div><dt>Size</dt><dd>{sizing?.text || (sizing && isNum(sizing.lotsThatFit) ? 'within 1R' : DASH)}</dd></div>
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
  </div>;
}
