'use client';
// T-3419 (owner 12 Nov 2026): the ONE Kite account selector (A, B, Both) in the header area of every page that shows
// money (Trades Today, History and Performance, Holdings). The choice is the viewer's (lib/account-choice: remembered
// in this browser, default B, the main book) and every money read on the page follows it. Drawn only when this machine
// reads more than one Kite account (`choices`: the server's account list). Each button names its account in its (?) title.
import {ACCOUNT_OPTIONS, showsAccounts, useAccountChoice} from '@/lib/account-choice';
import styles from './ui.module.css';

const titleOf = (key, choices) => (key === 'both'
  ? 'Each account side by side: its own figures, never added together'
  : choices.find(c => c.letter === key)?.label || `Account ${key.toUpperCase()}`);

export default function AccountSelector({choices}) {
  const [choice, setChoice] = useAccountChoice();
  if (!showsAccounts(choices)) return null;
  return <div className={styles.accountSeg} role="group" aria-label="Kite account" data-testid="account-selector">
    {ACCOUNT_OPTIONS.map(([key, label]) => <button key={key} type="button" aria-pressed={choice === key} data-account={key}
      title={titleOf(key, choices)} onClick={() => setChoice(key)}>{label}</button>)}
  </div>;
}
