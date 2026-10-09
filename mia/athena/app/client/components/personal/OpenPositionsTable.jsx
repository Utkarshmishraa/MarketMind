'use client';

import { Fragment, useState } from 'react';
import {
  DASH, LEVELS_LABEL, PERSONAL_LABEL, contractParts, displayNameOf, fmtInt, fmtPct, fmtPrice, fmtRupees, fmtTime, isNum,
  lastAlertAt, levelSummary, sizingChip, toneOf, verdictOf,
} from '@/lib/personal-trades';
import CopyKiteSymbol from './CopyKiteSymbol';
import PositionDetail from './OpenPositionCard';
import styles from './PersonalTrades.module.css';

const COLS = 12;
const keyOf = (p, i) => String(p.id ?? p.tradingsymbol ?? i);
const idOf = k => `pos-${k.replace(/[^\w-]/g, '_')}`;

function Row({ p, k, open, onToggle, onSync, syncing }) {
  const id = idOf(k);
  const c = contractParts(p);
  const lv = levelSummary(p);
  const verdict = verdictOf(p);
  const size = sizingChip(p);
  const alertAt = lastAlertAt(p);
  const qty = isNum(p.quantity) ? fmtInt(Math.abs(Number(p.quantity))) : DASH;
  const name = p.tradingsymbol ? (p.name || displayNameOf(p)) : DASH;
  return <Fragment>
    <tr className={styles.row} data-open={open || undefined} onClick={onToggle}>
      <td className={styles.cName}>
        <button type="button" className={styles.toggle} aria-expanded={open} aria-controls={`${id}-detail`} id={id}
          onClick={e => { e.stopPropagation(); onToggle(); }}>
          <span className={styles.caret} aria-hidden="true">{open ? '▾' : '▸'}</span>
          <span className={styles.symbol}>{name}</span>
        </button>
        <CopyKiteSymbol symbol={p.tradingsymbol} exchange={p.exchange} compact />
      </td>
      <td className={styles.cSide} title={[c.strike, c.expiry ? `exp ${c.expiry}` : null, c.lots].filter(Boolean).join(' · ') || undefined}>
        <span data-bias={c.bias || undefined} className={styles.bias}>{c.head}</span> · {qty}
      </td>
      <td className={`${styles.num} ${styles.cAvg}`}>{fmtPrice(p.avg_price)}</td>
      <td className={`${styles.num} ${styles.cLtp}`}>{fmtPrice(p.ltp)}</td>
      <td className={`${styles.num} ${styles.cPnl}`} data-contract-field="gross_since_entry" data-tone={toneOf(p.gross_since_entry)} title={p.gross_since_entry_basis || p.gross_since_entry_reason || undefined}>{fmtRupees(p.gross_since_entry)}</td>
      <td className={`${styles.num} ${styles.cPct}`} data-tone={toneOf(p.pnl_pct)}>{fmtPct(p.pnl_pct)}</td>
      <td className={`${styles.num} ${styles.cSl}`} title={`${LEVELS_LABEL}: stop / trailing stop`}>{fmtPrice(lv.stop)} / {fmtPrice(lv.trail)}</td>
      <td className={`${styles.num} ${styles.cT1}`} title={LEVELS_LABEL}>{fmtPrice(lv.t1)}</td>
      <td className={`${styles.num} ${styles.cT2}`} title={LEVELS_LABEL}>{fmtPrice(lv.t2)}</td>
      <td className={styles.cVerdict}>{verdict
        ? <span className={styles.chip} data-tone={verdict.tone}
          title={`${verdict.headline} — ${LEVELS_LABEL}. Computed by the Trade Tracker from the technical stop, trail and targets only; no order is placed.`}>{verdict.action}</span>
        : DASH}</td>
      <td className={styles.cSize}>{size.label === DASH ? DASH
        : <span className={styles.chip} data-tone={size.tone} title={`Sizing information, not an instruction: ${size.title}`}>{size.label}</span>}</td>
      <td className={`${styles.num} ${styles.cAlert}`} title="Time of the newest Tracker event (IST)">{alertAt ? fmtTime(alertAt) : DASH}</td>
    </tr>
    {open ? <tr className={styles.detailRow} id={`${id}-detail`}>
      <td colSpan={COLS}>
        <PositionDetail position={p} onSync={onSync} syncing={syncing} />
      </td>
    </tr> : null}
  </Fragment>;
}

// Dense blotter: one ~34 px row per open personal position; click, or Enter/Space on the name, expands the detail strip.
// Display only: no order buttons anywhere. The verdict and the sizing flag come from the Trade Tracker unchanged.
// defaultOpen: row keys that start expanded (tests, deep links); the user toggles afterwards.
export default function OpenPositionsTable({ items, onSync, syncing, defaultOpen = [] }) {
  const rows = Array.isArray(items) ? items : [];
  const [openKeys, setOpenKeys] = useState(() => new Set(defaultOpen));
  const toggle = k => setOpenKeys(prev => { const next = new Set(prev); if (next.has(k)) next.delete(k); else next.add(k); return next; });
  if (!rows.length) return null;
  // Explicit roles keep the table semantics on phones, where CSS turns the rows into two-line grids.
  return <div className={styles.openWrap}>
    <table className={styles.openTable} role="table">
      <caption className={styles.srOnly}>{PERSONAL_LABEL}: open positions from Kite via the Trade Tracker. MIA rule levels are decision support, not advice.</caption>
      <thead role="rowgroup"><tr role="row">
        <th scope="col" role="columnheader" className={styles.cName}>{PERSONAL_LABEL}</th>
        <th scope="col" role="columnheader" className={styles.cSide}>Side · qty</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cAvg}`}>Avg ₹</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cLtp}`}>LTP</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cPnl}`}>P&amp;L ₹</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cPct}`}>P&amp;L %</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cSl}`} title={LEVELS_LABEL}>SL / trail</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cT1}`} title={LEVELS_LABEL}>T1</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cT2}`} title={LEVELS_LABEL}>T2</th>
        <th scope="col" role="columnheader" className={styles.cVerdict}>Verdict</th>
        <th scope="col" role="columnheader" className={styles.cSize}>Size</th>
        <th scope="col" role="columnheader" className={`${styles.num} ${styles.cAlert}`}>Alert</th>
      </tr></thead>
      <tbody role="rowgroup">
        {rows.map((p, i) => { const k = keyOf(p, i); return <Row key={k} p={p} k={k} open={openKeys.has(k)} onToggle={() => toggle(k)} onSync={onSync} syncing={syncing} />; })}
      </tbody>
    </table>
  </div>;
}
