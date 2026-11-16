'use client';
// Owner 16 Nov 2026 (one job per alert surface, ./surfaces.js): the bell's panel. Today's alerts by time, each with its
// state now (sent, target hit, stopped, ended, not sent, taken), filtered by kind; an entry opens its idea or trade and
// marks it seen (the one acknowledgement the rail and the banner read too). It is the place to look back: no levels and
// no sentence (those are the banner's and the card's). The full record stays on Ideas › Review › Alert history.
import {useState} from 'react';
import {Chip} from '@/components/ui/StateLine';
import ChoiceChips from '@/components/ui/ChoiceChips';
import {BELL_KINDS} from './surfaces';
import {ALERT_HISTORY_HREF} from './alert-count';
import styles from './AlertBox.module.css';

export const BELL_SHOWN = 40;
const STATE_TONE = {'Target hit': 'ok', Taken: 'ok', Stopped: 'crit', Sent: 'info', 'Not sent': 'dec', Ended: 'dec'};

/** rows: surfaces.js bellView rows (all kinds, newest first); onOpen(row): acknowledge and go. */
export default function AlertHistory({rows = [], onOpen = () => {}, state = 'ok'}) {
  const [kind, setKind] = useState('all');
  const counts = {all: rows.length, idea: 0, trade: 0, system: 0};
  for (const r of rows) counts[r.kind] = (counts[r.kind] || 0) + 1;
  const shown = (kind === 'all' ? rows : rows.filter((r) => r.kind === kind)).slice(0, BELL_SHOWN);
  return (
    <div className={styles.history} data-testid="alert-history">
      <ChoiceChips label="Show alerts of" testId="alert-history-kinds" value={kind} onChoose={setKind}
        choices={BELL_KINDS.map(([id, label]) => ({id, label, count: counts[id] || 0}))} />
      <ol className={styles.list} data-testid="alert-history-rows">
        {shown.map((r) => (
          <li key={r.id} className={styles.historyRow} data-kind={r.kind} data-unread={r.unread ? 'true' : undefined} data-alert={r.id}>
            <button type="button" className="ui-plain" onClick={() => onOpen(r)} disabled={!r.href}
              title={r.href ? `Open ${r.contract || 'this alert'}` : undefined}>
              <span className={styles.historyTime}>{r.time}</span>
              <b>{r.word}</b>
              <span className={styles.historyWhat}>{r.contract}</span>
              <Chip tone={STATE_TONE[r.state] || 'dec'} data-testid="alert-history-state">{r.state}</Chip>
            </button>
          </li>
        ))}
        {!shown.length ? <li className={styles.empty}>{state === 'loading' ? 'Checking…' : 'No alert today.'}</li> : null}
      </ol>
      <a className={styles.seeAll} href={ALERT_HISTORY_HREF} data-testid="alert-see-all">Every alert today, with its record ›</a>
    </div>
  );
}
