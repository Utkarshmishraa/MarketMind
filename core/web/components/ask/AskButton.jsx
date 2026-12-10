'use client';
// T-2450 / T-2524: the floating Ask MarketMind button (bottom right, every page), one drawing for the shell's launcher
// (before the panel's code is loaded) and the panel (after), so the button never changes when the panel arrives. A phone
// draws no floating button (it covered row text): Ask is an item of the header's ? menu there.
import {forwardRef} from 'react';
import styles from './AskMarketMind.module.css';

const AskButton = forwardRef(function AskButton({subject = null, expanded = false, onClick}, ref) {
  return (
    <button ref={ref} type="button" className={styles.fab} data-testid="ask-button" aria-haspopup="dialog"
      aria-expanded={expanded} aria-controls="ask-panel" onClick={onClick} aria-label="Ask MarketMind"
      title={subject ? `Ask MarketMind about ${subject}` : 'Ask MarketMind'}>
      <span aria-hidden="true">?</span><span className={styles.fabText} aria-hidden="true">Ask</span>
    </button>
  );
});

export default AskButton;
