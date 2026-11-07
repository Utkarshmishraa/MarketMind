'use client';

import {isNum} from '@/lib/personal-trades';
import {plainText} from './plain-basis';
import {UNAVAILABLE_VALUE} from '@/lib/missing-words';   // T-1697: not the whole Trades model (the Dashboard shows this card)
import styles from './TradeParts.module.css';
import {exactMoney} from '@/lib/ui-core/money.js';

const FIGURES = {
  since_entry: [
    ['Gross', 'gross_since_entry'],
    ['Charges', 'charges_since_entry'],
    ['Net', 'net_since_entry'],
  ],
  today: [
    ['P&L today', 'pnl_today'],
    ['Charges today', 'charges_today'],
    ['Net today', 'net_today'],
  ],
};

/** Display the Trade Tracker's contract outputs as provided; never reconstruct net or replace unknowns with zero. */
export default function PnlContractFigures({items, scope = 'since_entry', testid = 'pnl-contract', dayWords = null}) {
  const rows = Array.isArray(items) ? items : items ? [items] : [];
  // T-3178: off-market a row's day figures are the last session's, so they carry that session's name, never "today"
  const figures = (FIGURES[scope] || FIGURES.since_entry).map(([label, field]) => [dayWords ? label.replace(/today$/, `· ${dayWords}`) : label, field]);
  if (!rows.length) return null;
  const values = figures.map(([label, field]) => {
    const known = rows.filter(row => isNum(row?.[field]));
    const missing = rows.find(row => !isNum(row?.[field]));
    const value = known.length === rows.length ? known.reduce((sum, row) => sum + Number(row[field]), 0) : null;
    const reason = missing ? (missing[`${field}_reason`] || `${field} unavailable from your trade record`) : null;
    const basis = [...new Set(rows.map(row => row?.[`${field}_basis`]).filter(Boolean))].join('; ');
    return {label, field, value, reason, basis, plainBasis: plainText(basis), plainReason: plainText(reason)};
  });
  return <div className={styles.pnlContract} data-testid={testid} aria-label={`Your trade record P&L contract ${scope === 'today' ? 'today' : 'since entry'}`}>
    <div className={styles.pnlFigures}>
      {/* owner 5 Nov 03:08: tooltips in words (never the raw field or basis codes); a missing figure's reason is already the text */}
      {values.map(item => <span key={item.field} data-contract-field={item.field} title={item.value == null ? undefined : item.plainBasis || undefined}>
        <b>{item.label}</b> {item.value == null ? `${UNAVAILABLE_VALUE}${item.reason ? ` · ${item.plainReason}` : ''}` : exactMoney(item.value, {sign: true})}
      </span>)}
    </div>
    <small>{values.map(item => `${item.label}: ${item.plainBasis || (item.reason ? `${UNAVAILABLE_VALUE} (${item.plainReason})` : 'basis unavailable')}`).join(' · ')}</small>
  </div>;
}
