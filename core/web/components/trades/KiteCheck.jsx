'use client';
// Owner 8 Nov 2026 (Trades rebuild): "Check against Kite": Kite's own positions beside your trade record, by contract,
// at the same live prices, before charges (worked out by the trades service: core/trades/kite_check.py). Match or
// differences, and each contract's figures; "not compared" or "could not be read" says why. Presentation only.
import Help, {Word} from './Help';
import {DASH, amount, price, shortContract, wordTone} from './trades-words';
import styles from './Trades.module.css';
import {accountTitle} from '@/lib/account-choice';

/** T-3848 (live 17 Nov 2026: one combined "match" shown alike under A, B and Both, unlabelled): which accounts this one
 *  check covers, as the service names them; two or more: said to be one check of them together, whatever the choice. */
export function KiteCheckCovers({covers}) {
  const list = Array.isArray(covers) ? covers.filter(Boolean) : [];
  if (!list.length) return null;
  const names = list.map(accountTitle);
  return <p className="ui-state" data-testid="kite-check-covers" data-count={list.length}>
    {list.length > 1 ? `One check of ${names.join(' and ')} together` : `${names[0]} only`}</p>;
}

/** T-4039: the words of the card's heading: one check's word, or each account's side by side (Both). */
export function kiteCheckWord(part) {
  if (Array.isArray(part?.accounts)) {
    const words = part.accounts.filter(b => b?.word).map(b => `${b.account ? accountTitle(b.account) + ' ' : ''}${b.word}`);
    return words.join(' · ');
  }
  return part?.word || '';
}

export default function KiteCheck({part}) {
  if (!part) return <p className="ui-state" aria-busy="true">Reading the check against Kite…</p>;
  // T-4039: Both = each Kite account's own check, one block after the other (never one mixed total)
  if (Array.isArray(part.accounts)) return <div data-testid="kite-check-accounts">
    {part.accounts.map(b => <KiteCheck key={b?.account?.id || b?.account?.label} part={b} />)}</div>;
  const rows = Array.isArray(part.rows) ? part.rows : [];
  return <div data-testid="kite-check" data-state={part.state}>
    <KiteCheckCovers covers={part.covers} />
    <p className={styles.fileHead}><span>Kite</span> <b className={styles.num}>{amount(part.kite_total)}</b>
      <span>· Your record</span> <b className={styles.num}>{amount(part.mm_total)}</b>
      <Word word={part.word} tone={wordTone(part.word)} /><Help text={[part.reason, part.sources].filter(Boolean).join(' ')} /></p>
    {/* one row per contract, its figures wrapping under its name (never a wide table that scrolls or cuts) */}
    {rows.length ? <ul className={styles.list} aria-label="Kite and your record by contract">{rows.map(r => (
      <li key={r.symbol || r.name} data-testid="kite-row" data-word={r.word} className={styles.kiteRow}>
        <b className={styles.name} title={r.name}>{shortContract(r.name)}</b>
        <span className={styles.facts}>
          <span>Kite <b className={styles.num}>{r.kite_pnl == null ? DASH : amount(r.kite_pnl)}</b></span>
          <span>Record <b className={styles.num}>{amount(r.mm_pnl)}</b></span>
          <span>Difference <b className={styles.num}>{amount(r.difference)}</b></span>
          {r.kite_qty != null ? <span>{r.kite_qty} qty · avg <b className={styles.num}>{price(r.kite_avg)}</b></span> : null}
        </span>
        <Word word={r.word} tone={wordTone(r.word)} />
      </li>))}</ul> : null}
  </div>;
}
