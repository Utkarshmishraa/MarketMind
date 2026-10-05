'use client';

import { useRef, useState } from 'react';
import styles from './PersonalTrades.module.css';

// User 5 Oct 2026: every shared trade must be findable in Zerodha without typing. Shows the exact Kite
// tradingsymbol (e.g. NIFTY26O0622400CE) and copies it; pasting it into Kite's search finds the instrument.
// Clipboard only — nothing here talks to Kite or places an order.
// compact: the code stays in the DOM (selection fallback, screen readers) but only the Copy button is visible.
const CODE = { fontFamily: 'Consolas, "Courier New", monospace', fontSize: '11px', userSelect: 'all' };
const HIDDEN = { ...CODE, position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap' };
export default function CopyKiteSymbol({ symbol, exchange, compact = false }) {
  const textRef = useRef(null);
  const [state, setState] = useState('Copy');
  if (!symbol) return null;

  const settle = text => {
    setState(text);
    setTimeout(() => setState('Copy'), 1500);
  };
  const selectText = () => {
    const node = textRef.current;
    if (node && typeof window !== 'undefined' && window.getSelection) {
      const range = document.createRange();
      range.selectNodeContents(node);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    settle('Selected — Ctrl+C');
  };
  const copy = event => {
    event.preventDefault();
    event.stopPropagation();
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(symbol).then(() => settle('Copied'), selectText);
      } else {
        selectText();
      }
    } catch {
      selectText();
    }
  };

  return <span className={styles.source}>
    <code ref={textRef} title={`Kite tradingsymbol${exchange ? ` · exchange ${exchange}` : ''}`}
      style={compact ? HIDDEN : CODE}>{symbol}</code>
    {' '}
    <button type="button" className={styles.button} onClick={copy}
      title="Copy the Kite symbol — paste into Kite search" aria-label={`Copy Kite symbol ${symbol}`}>{state}</button>
  </span>;
}
