'use client';

import {
  DASH, LEVELS_LABEL, PERSONAL_LABEL, closedRMultiple, computeTotals, outcomeLabel, displayNameOf, fmtDateTime, fmtHold, fmtInt, fmtPct, fmtPrice, fmtRMultiple, fmtRupees, isNum, toneOf,
} from '@/lib/personal-trades';
import CopyKiteSymbol from './CopyKiteSymbol';
import styles from './PersonalTrades.module.css';

function levelsText(l) {
  if (!l || (!isNum(l.stop) && !(Array.isArray(l.targets) && l.targets.length))) return DASH;
  const t = (Array.isArray(l.targets) ? l.targets : []).map((v, i) => `T${i + 1} ${fmtPrice(v)}`).join(' · ');
  return `SL ${fmtPrice(l.stop)}${t ? ` · ${t}` : ''}`;
}

export default function ClosedTradesTable({ items }) {
  const rows = Array.isArray(items) ? items : [];
  const totals = computeTotals(rows);
  if (!rows.length) return <p className={styles.empty}>No closed personal trades in this range.</p>;
  return <div className={styles.tableWrap}>
    <table className={styles.table}>
      <caption className={styles.srOnly}>Closed personal trades — source: Trade Tracker personal ledger (Kite fills and Console tradebook import)</caption>
      <thead><tr>
        <th scope="col">{PERSONAL_LABEL}</th>
        <th scope="col">Entry</th>
        <th scope="col" className={styles.num}>Entry ₹</th>
        <th scope="col">Exit</th>
        <th scope="col" className={styles.num}>Exit ₹</th>
        <th scope="col" className={styles.num}>Qty</th>
        <th scope="col" className={styles.num}>Gross</th>
        <th scope="col" className={styles.num} title="Charges from config/costs.yaml: brokerage per executed order, STT, exchange, SEBI, stamp, GST. Hover a value for its breakdown.">Charges</th>
        <th scope="col" className={styles.num}>Net</th>
        <th scope="col" className={styles.num} title="R-multiple = a multiple of the trade's own risk (entry to the stop recorded at entry), gross / net of charges. Not 1R.">R-multiple (gross / net)</th>
        <th scope="col" className={styles.num}>Hold</th>
        <th scope="col">Outcome</th>
        <th scope="col" title={LEVELS_LABEL}>MIA levels at entry</th>
      </tr></thead>
      <tbody>
        {rows.map((t, i) => <tr key={t.id ?? i}>
          <td>{t.tradingsymbol ? displayNameOf(t) : DASH}<small>{[t.kind, t.underlying].filter(Boolean).join(' · ') || PERSONAL_LABEL}</small>
            <CopyKiteSymbol symbol={t.tradingsymbol} exchange={t.exchange} compact /></td>
          <td>{fmtDateTime(t.entry_at)}</td>
          <td className={styles.num}>{fmtPrice(t.entry_price)}</td>
          <td>{fmtDateTime(t.exit_at)}</td>
          <td className={styles.num}>{fmtPrice(t.exit_price)}</td>
          <td className={styles.num}>{fmtInt(t.quantity)}</td>
          <td className={styles.num} data-contract-field="gross_since_entry" data-tone={toneOf(t.gross_since_entry)} title={t.gross_since_entry_basis || t.gross_since_entry_reason || undefined}>{fmtRupees(t.gross_since_entry)}</td>
          <td className={styles.num} data-contract-field="charges_since_entry" title={t.charges_since_entry_basis || t.charges_since_entry_reason || undefined}>{fmtRupees(t.charges_since_entry, { signed: false })}</td>
          <td className={styles.num} data-contract-field="net_since_entry" data-tone={toneOf(t.net_since_entry)} title={t.net_since_entry_basis || t.net_since_entry_reason || undefined}>{fmtRupees(t.net_since_entry)}</td>
          {(() => { const r = closedRMultiple(t); return <td className={styles.num} data-tone={toneOf(r.net)}
            title={r.basis ? `R-multiple of ${r.basis}` : undefined}>{r.text}
            {t.exit_slip?.text ? <small data-testid="exit-slip" title={t.exit_slip.text}>{t.exit_slip.text}</small> : null}</td>; })()}
          <td className={styles.num}>{fmtHold(t.hold_minutes)}</td>
          <td>{(() => { const o = outcomeLabel(t); return o.noStop
            ? <span className={styles.noStop} title={o.title} data-testid="no-stop">{o.label}</span>
            : <span title={o.title}>{o.label}</span>; })()}</td>
          <td title={LEVELS_LABEL}>{levelsText(t.levels_at_entry)}</td>
        </tr>)}
      </tbody>
      <tfoot><tr>
        <td colSpan={6} title={`Gross ${fmtRupees(totals.gross)} over ${totals.grossCount} trades · charges ${fmtRupees(totals.charges, { signed: false })}`}>
          {totals.count} trade{totals.count === 1 ? '' : 's'} · win rate {totals.winRate == null ? DASH : fmtPct(totals.winRate).replace(/^\+/, '')}
          {totals.priced < totals.count ? ` (of ${totals.priced} with net P&L)` : ''}
        </td>
        <td className={styles.num} data-tone={toneOf(totals.gross)}>{fmtRupees(totals.gross)}</td>
        <td className={styles.num}>{fmtRupees(totals.charges, { signed: false })}</td>
        <td className={styles.num} data-tone={toneOf(totals.net)} title="Σ net of the trades with known charges">{fmtRupees(totals.net)}</td>
        <td className={styles.num} data-tone={toneOf(totals.avgR)} title="Average net R-multiple (trades with a recorded stop)">{fmtRMultiple(totals.avgR)}</td>
        <td colSpan={3}>Worst: {totals.worst ? `${totals.worst.tradingsymbol ? displayNameOf(totals.worst) : DASH} ${fmtRupees(totals.worst.net_pnl)}` : DASH}</td>
      </tr></tfoot>
    </table>
  </div>;
}
