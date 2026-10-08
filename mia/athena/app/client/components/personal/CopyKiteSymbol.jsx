'use client';

import { useEffect, useRef, useState } from 'react';
import { cleanCopyText, copyPlainText } from '@/lib/clipboard';
import { kiteSymbol } from '@/lib/personal-trades';
import styles from './PersonalTrades.module.css';

// User 5 Oct 2026: every shared trade must be findable in Zerodha without typing. Shows the exact Kite
// tradingsymbol (e.g. NIFTY26O0622400CE) and copies it; pasting it into Kite's search finds the instrument.
// Clipboard only — nothing here talks to Kite or places an order.
// compact: the code stays in the DOM (screen readers) but only the Copy button is visible.
// T-386 (user 7 Oct): the symbol is normalised first (kiteSymbol: no "NFO:" prefix, no hidden or non-breaking
// characters), and the copy writes PLAIN TEXT on every page, including the plain-HTTP LAN page where
// navigator.clipboard does not exist (lib/clipboard.js: textarea + execCommand fallback). Button labels are plain
// ASCII words ("Copy", "Copied", "Copy failed - select and copy").
// T-386 follow-up: bidi marks, soft hyphens and the like are removed before the symbol check too (cleanCopyText).
const CODE = { fontFamily: 'Consolas, "Courier New", monospace', fontSize: '11px', userSelect: 'all' };
const HIDDEN = { ...CODE, position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap' };
export const COPY_LABEL = { idle: 'Copy', done: 'Copied', manual: 'Copy failed - select and copy' };

export default function CopyKiteSymbol({ symbol, exchange, compact = false }) {
  const textRef = useRef(null);
  const timer = useRef(null);
  const [state, setState] = useState('idle');
  const [manual, setManual] = useState(false);   // both copy paths failed: show the code so it can be selected by hand
  useEffect(() => () => clearTimeout(timer.current), []);
  const exact = kiteSymbol(symbol == null ? symbol : cleanCopyText(symbol));
  if (!exact) return null;

  const settle = next => {
    setState(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState('idle'), next === 'manual' ? 4000 : 1500);
  };
  const selectText = () => {
    setManual(true);
    const node = textRef.current;
    if (node && typeof window !== 'undefined' && window.getSelection) {
      const range = document.createRange();
      range.selectNodeContents(node);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    settle('manual');
  };
  const copy = event => {
    event.preventDefault();
    event.stopPropagation();
    copyPlainText(exact).then(() => settle('done'), selectText);
  };

  return <span className={styles.source}>
    <code ref={textRef} title={`Kite tradingsymbol${exchange ? ` · exchange ${exchange}` : ''}`}
      style={compact && !manual ? HIDDEN : CODE}>{exact}</code>
    {' '}
    <button type="button" className={styles.button} onClick={copy} data-copy-state={state}
      title="Copy the Kite symbol, then paste it into Kite search" aria-label={`Copy Kite symbol ${exact}`}>{COPY_LABEL[state]}</button>
  </span>;
}
