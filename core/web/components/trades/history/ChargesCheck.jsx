'use client';
// T-3397 (owner 12 Nov 2026): Trades > History "Charges check": Kite's own charges calculation of today's fills (its
// contract note) against our charges model, worked out by the trades service (core/trades/kite_calcs.py charges_check,
// GET /api/trades/personal/kite-charges): the totals, the biggest difference, and the orders our model cannot price or
// Kite's answer did not match, said plainly. Presentation only; read only (a calculation, nothing is ordered).
// T-3849 (17 Nov 2026: Account B's charges were shown unlabelled under A, B and Both): the read follows the page's
// account choice (?account=a|b|both) and the card names the account each answer is; Both is each account's own check,
// one after the other, never one mixed total.
import Loading from '@/components/ui/Loading';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {exactMoney} from '@/lib/ui-core/money.js';
import {DEFAULT_ACCOUNT, withAccount} from '@/lib/account-choice';
import {Chip} from '@/components/ui';
import {amount} from '../trades-words';
import styles from './History.module.css';

export const CHARGES_PATH = '/api/trades/personal/kite-charges';
export const chargesPath = (account = DEFAULT_ACCOUNT) => withAccount(CHARGES_PATH, account);

/** The account an answer is (its served label, e.g. "Account B (main)"), as the Trades account chips show it. */
export function AccountChip({account}) {
  return account?.label ? <Chip data-testid="charges-account" data-account={account.letter}>{account.label}</Chip> : null;
}

function OneCheck({data}) {
  if (data.state !== 'ok') return <p className="ui-state" data-testid="charges-not-read"><AccountChip account={data.account} />{' '}
    Charges check not read: {data.reason || 'no answer'}</p>;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  return <div data-testid="charges-check" data-account={data.account?.letter}>
    <p data-testid="charges-headline"><AccountChip account={data.account} />{' '}{data.headline}</p>
    {data.biggest?.line ? <p className={styles.dim} data-testid="charges-biggest">{data.biggest.line}</p> : null}
    {(data.notes || []).map(n => <p key={n} className="ui-state" data-tone="watch" data-testid="charges-note">{n}</p>)}
    {rows.length ? <details data-testid="charges-rows"><summary className={styles.dim}>Each order</summary>
      <ul aria-label="Kite's charges and ours by order">{rows.map((r, i) => <li key={`${r.name}-${i}`} data-status={r.status}>
        <b>{r.name}</b>{' '}<span>Kite {exactMoney(r.kite)} · ours {exactMoney(r.ours)}{r.diff ? ` · ${amount(r.diff)}` : ''}</span>{' '}
        <small>{r.word}{r.most_in && r.diff ? `, mostly ${r.most_in}` : ''}</small></li>)}</ul>
    </details> : null}
    <p className={styles.dim}><small>{data.basis}</small></p>
  </div>;
}

/** The card's body for one answer (pure: tests render it with a fixed answer). */
export function ChargesCheckBody({data, error = ''}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="charges-unreadable">Charges check not read: {error}</p>;
  if (!data) return <Loading label="Reading Kite's charges…" lines={1} />;
  if (Array.isArray(data.accounts)) return <div data-testid="charges-accounts">{data.accounts.map(block =>
    <OneCheck key={block.account?.id} data={block} />)}</div>;
  return <OneCheck data={data} />;
}

/** The card (its own read per account choice, kept a minute; History only). */
export default function ChargesCheck({account = DEFAULT_ACCOUNT}) {
  const q = useQuery({queryKey: ['trades', 'kite-charges', account], retry: false, refetchOnWindowFocus: false, staleTime: 60_000,
    queryFn: () => getJson(`${trackerBaseUrl()}${chargesPath(account)}`, {maxAgeMs: 60_000})});
  return <ChargesCheckBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} />;
}
