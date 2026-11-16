'use client';
// Owner 8 Nov 2026 (Trades rebuild), owner 10 Nov 2026: a figure's source or rule behind a ?, in one short line. The ? is the app's one popover
// (components/ui/Popover: Esc and a click outside close it, focus returns to the ?).
import Popover from '@/components/ui/Popover';
import styles from './Trades.module.css';
import {Chip} from '@/components/ui';

export default function Help({text, label = 'What this means'}) {
  if (!text) return null;
  return <Popover label={label} title={text} trigger="?" width={260} wrapClassName={styles.help} triggerClassName={styles.helpButton}
    panelClassName={styles.helpLine} panelProps={{'data-testid': 'help-line'}}>{text}</Popover>;
}

/** The one status word of a row, as a chip. */
export function Word({word, tone}) {
  return <Chip tone={tone} data-testid="status-word">{word}</Chip>;
}
