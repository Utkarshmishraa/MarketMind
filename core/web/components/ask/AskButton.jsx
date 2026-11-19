'use client';
// T-2450 / T-2524: the floating Ask MarketMind button (bottom right, every page), one drawing for the shell's launcher
// (before the panel's code is loaded) and the panel (after), so the button never changes when the panel arrives.
import {forwardRef} from 'react';
import {useScrollAway} from '@/lib/scroll-away';
import styles from './AskMarketMind.module.css';

const AskButton = forwardRef(function AskButton({subject = null, expanded = false, onClick}, ref) {
  // T-3950: on a phone (the CSS moves it only there) it steps out of the way while the page scrolls down; never while its panel is open
  const away = useScrollAway(!expanded);
  return (
    <button ref={ref} type="button" className={styles.fab} data-testid="ask-button" data-away={away ? 'true' : undefined} aria-haspopup="dialog"
      aria-expanded={expanded} aria-controls="ask-panel" onClick={onClick} aria-label="Ask MarketMind"
      title={subject ? `Ask MarketMind about ${subject}` : 'Ask MarketMind'}>
      <span aria-hidden="true">?</span><span className={styles.fabText} aria-hidden="true">Ask</span>
    </button>
  );
});

export default AskButton;
