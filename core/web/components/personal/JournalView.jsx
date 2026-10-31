'use client';
// T-391 / T-2507 C (design 8.2 Trades > History): Journal and evening notes. The evening notes with screenshots (the one
// home, anchor #evening-notes), the ManualTradeJournal (T-166/T-385, MANUAL records, evidence only) and, last and
// folded, the Console tradebook import. The contract-note reconcile has no backend endpoint yet: owner 17 Oct, a
// feature that does not exist takes one short line (detail in its tooltip, no ticket id).
import ManualTradeJournal from '../ManualTradeJournal';
import EveningNotes from './EveningNotes';
import TradebookImport from './TradebookImport';
import {ticket} from './model';
import styles from './PersonalTrades.module.css';

export const RECONCILE_DETAIL = 'Not built yet: there is no reconcile service. When it exists it will match your Kite fills against the Console '
  + 'tradebook by trade id, quantity and price, and compare the modelled charges (costs.yaml) with the contract-note total. '
  + 'It never corrects anything: the Console tradebook and the contract note are the record of truth.';

export function ReconcileBlock() {
  const t = ticket('T-391.BE2');
  return <p className={styles.dim} data-testid="reconcile" data-state="not-built" data-ticket={t?.id} title={RECONCILE_DETAIL}>
    {t?.owner || 'Reconcile with the contract note: not available yet'}
  </p>;
}

export default function JournalView({onImport, onImported, schedule = null}) {
  return <div className={styles.stack}>
    <EveningNotes />
    {/* T-385: Kite rows are not repeated here (kite={false}); records are MANUAL, evidence only, never risk inputs. */}
    <ManualTradeJournal kite={false} title="Manual trade journal (MANUAL, outside this Kite account)" schedule={schedule} />
    <details className={styles.panel} data-testid="tradebook-import">
      <summary><h2 id="pt2-import" className={styles.inlineHead}>Import tradebook</h2></summary>
      <TradebookImport onImport={onImport} onImported={onImported} />
      <p className={styles.dim}>Kite&apos;s API gives only today&apos;s orders and fills; older history comes from the Console tradebook import. The Console export range is not verified (cite Zerodha with a date before relying on it).</p>
      <ReconcileBlock />
    </details>
  </div>;
}
