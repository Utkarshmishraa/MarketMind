'use client';
// T-391 Journal, import and reconcile view. The ManualTradeJournal (T-166/T-385, MANUAL records, evidence only) and the
// Console tradebook import stay reachable here on the PC. The nightly reconcile has no backend endpoint yet: it is
// UNAVAILABLE with its backend ticket, never a made-up "matched".
import {backendFetch} from '@/lib/api-client';
import ManualTradeJournal from '../ManualTradeJournal';
import TradebookImport from '../personal/TradebookImport';
import {unavailableText} from './model';
import styles from './PersonalTradesV2.module.css';

export function ReconcileBlock() {
  return <section className={styles.panel} aria-labelledby="pt2-rec" data-testid="reconcile">
    <h2 id="pt2-rec">Reconcile the day</h2>
    <p className={styles.warn}>{unavailableText('no reconcile endpoint exists yet', 'T-391.BE2')}</p>
    <p className={styles.note}>When it exists it will match your Kite fills against the Console tradebook by trade id, quantity and price (matched / unmatched), compare the modelled charges with the contract-note total and show any difference. It never corrects anything (T-376): the Console tradebook and the contract note are the record of truth; charges here are modelled from costs.yaml.</p>
  </section>;
}

export default function JournalView({phone, onImported}) {
  if (phone) {
    return <section className={styles.panel} data-testid="journal-phone">
      <h2>Journal, import and reconcile</h2>
      <p className={styles.note}>Read-only on the phone: the manual journal, the tradebook import and the reconcile are done on the PC.</p>
      <ReconcileBlock />
    </section>;
  }
  return <div className={styles.stack}>
    <ReconcileBlock />
    <section className={styles.panel} aria-labelledby="pt2-import">
      <h2 id="pt2-import">Console tradebook import</h2>
      <TradebookImport fetcher={backendFetch} onImported={onImported} />
      <p className={styles.dim}>Kite&apos;s API gives only today&apos;s orders and fills; older history comes from the Console tradebook import. The Console export range is UNVERIFIED (cite Zerodha with a date before relying on it).</p>
    </section>
    {/* T-385: Kite rows are not repeated here (kite={false}); records are MANUAL, evidence only, never risk inputs. */}
    <ManualTradeJournal kite={false} title="Manual trade journal (MANUAL, outside this Kite account)" />
  </div>;
}
