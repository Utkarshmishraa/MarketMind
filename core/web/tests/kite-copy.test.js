import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { createElement } from 'react';
import { cleanCopyText, copyPlainText, execCommandCopy } from '../lib/clipboard.js';
import { kiteDisplayName, kiteSymbol, parseTradingsymbol } from '../lib/personal-trades.js';
import CopyKiteSymbol, { COPY_LABEL } from '../components/personal/CopyKiteSymbol.jsx';

// T-386 (user 7 Oct): "copy symbol" must paste the exact Kite tradingsymbol, also on the plain-HTTP LAN page
// (http://<LAN-IP>:3010) where navigator.clipboard does not exist. SIMULATED symbols, no broker call.

// A minimal document: records what the off-screen textarea held at the moment execCommand('copy') ran.
function fakeDocument({ execResult = true, throws = false } = {}) {
  const copied = [];
  const children = new Set();
  const selection = { rangeCount: 0, removeAllRanges: vi.fn(), addRange: vi.fn(), getRangeAt: () => null };
  const doc = {
    activeElement: null,
    body: { appendChild: (n) => children.add(n), removeChild: (n) => children.delete(n) },
    createElement: () => {
      const node = { value: '', style: {}, attrs: {}, selected: false,
        setAttribute(k, v) { this.attrs[k] = v; }, focus() { doc.activeElement = this; }, select() { this.selected = true; },
        setSelectionRange() { this.selected = true; } };
      return node;
    },
    getSelection: () => selection,
    execCommand: vi.fn((command) => {
      if (throws) throw new Error('blocked');
      const area = [...children][0];
      if (command === 'copy' && area && area.selected) copied.push(area.value);
      return execResult;
    }),
  };
  return { doc, copied, children };
}

describe('kiteSymbol: the exact Kite tradingsymbol', () => {
  it('drops an exchange prefix, edge and non-breaking spaces, zero-width characters and a BOM', () => {
    expect(kiteSymbol('NFO:NIFTY26O1322550CE')).toBe('NIFTY26O1322550CE');
    expect(kiteSymbol(' NIFTY26O1322550CE\u00a0')).toBe('NIFTY26O1322550CE');
    expect(kiteSymbol('\ufeffNIFTY26O13\u200b22550CE')).toBe('NIFTY26O1322550CE');
    expect(kiteSymbol('banknifty26oct52000pe')).toBe('BANKNIFTY26OCT52000PE');
    expect(kiteSymbol('ＮＩＦＴＹ26OCTFUT')).toBe('NIFTY26OCTFUT');            // full-width letters (NFKC)
    expect(kiteSymbol('M&M')).toBe('M&M');
    expect(kiteSymbol('BAJAJ-AUTO')).toBe('BAJAJ-AUTO');
  });
  it('never invents a symbol from a display label or junk', () => {
    expect(kiteSymbol('NIFTY 13th w OCT 22550 CE')).toBeNull();
    expect(kiteSymbol('')).toBeNull();
    expect(kiteSymbol(null)).toBeNull();
    expect(kiteSymbol('<b>x</b>')).toBeNull();
  });
  it('the parser and the plain Kite label read a symbol with hidden characters or a prefix', () => {
    expect(parseTradingsymbol('NFO:NIFTY26O1322550CE')).toMatchObject({ style: 'WEEKLY', underlying: 'NIFTY', month: 10, day: 13, strike: 22550 });
    expect(kiteDisplayName({ tradingsymbol: '\u200bNIFTY26O1322550CE ' })).toBe('NIFTY 13th w OCT 22550 CE');
    expect(kiteDisplayName({ tradingsymbol: 'NFO:BANKNIFTY26OCT52000PE' })).toBe('BANKNIFTY OCT 52000 PE');
  });
});

describe('copyPlainText', () => {
  it('plain-HTTP LAN page (no secure context, no navigator.clipboard): copies through textarea + execCommand', async () => {
    const { doc, copied, children } = fakeDocument();
    const win = { isSecureContext: false, navigator: {} };
    await expect(copyPlainText('NIFTY26O1322550CE', { win, doc })).resolves.toBe('execCommand');
    expect(copied).toEqual(['NIFTY26O1322550CE']);   // exactly the symbol, as plain text
    expect(children.size).toBe(0);                   // the helper textarea is removed again
  });
  it('even if an insecure page exposes a clipboard object, the synchronous fallback runs inside the click', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const { doc, copied } = fakeDocument();
    await copyPlainText('X1', { win: { isSecureContext: false, navigator: { clipboard: { writeText } } }, doc });
    expect(writeText).not.toHaveBeenCalled();
    expect(copied).toEqual(['X1']);
  });
  it('secure page: uses navigator.clipboard, and falls back when the browser refuses it', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const { doc, copied } = fakeDocument();
    const win = { isSecureContext: true, navigator: { clipboard: { writeText } } };
    await expect(copyPlainText('NIFTY26OCTFUT', { win, doc })).resolves.toBe('clipboard');
    expect(writeText).toHaveBeenCalledWith('NIFTY26OCTFUT');
    expect(copied).toEqual([]);
    win.navigator.clipboard.writeText = vi.fn().mockRejectedValue(new Error('denied'));
    await expect(copyPlainText('NIFTY26OCTFUT', { win, doc })).resolves.toBe('execCommand');
    expect(copied).toEqual(['NIFTY26OCTFUT']);
  });
  it('puts only plain text on the clipboard: zero-width, BOM, soft hyphen and bidi marks removed, NBSP as a space', async () => {
    expect(cleanCopyText('‎NIFTY26OCT­25000CE‏⁩')).toBe('NIFTY26OCT25000CE');
    expect(cleanCopyText(' https://x/y ')).toBe('https://x/y');
    const { doc, copied } = fakeDocument();
    await copyPlainText('﻿‎NIFTY26O1322550CE ', { win: { isSecureContext: false, navigator: {} }, doc });
    expect(copied).toEqual(['NIFTY26O1322550CE']);
    const writeText = vi.fn().mockResolvedValue(undefined);
    await copyPlainText('NIFTY26OCTFUT​', { win: { isSecureContext: true, navigator: { clipboard: { writeText } } }, doc });
    expect(writeText).toHaveBeenCalledWith('NIFTY26OCTFUT');
  });
  it('rejects (so the caller can offer manual selection) when nothing could copy', async () => {
    const { doc } = fakeDocument({ execResult: false });
    await expect(copyPlainText('X', { win: { isSecureContext: false, navigator: {} }, doc })).rejects.toThrow();
    expect(execCommandCopy('X', fakeDocument({ throws: true }).doc)).toBe(false);
    expect(execCommandCopy('X', undefined)).toBe(false);
    await expect(copyPlainText('', { win: {}, doc })).rejects.toThrow('Nothing to copy');
  });
});

describe('CopyKiteSymbol', () => {
  const html = (props) => renderToStaticMarkup(createElement(CopyKiteSymbol, props));
  it('shows and labels the exact symbol, never the exchange-qualified or padded value', () => {
    const out = html({ symbol: ' NFO:NIFTY26O1322550CE\u200b', exchange: 'NFO' });
    expect(out).toContain('>NIFTY26O1322550CE</code>');
    expect(out).toContain('font-size:var(--f14)');   // owner 16 Nov 2026: the one type scale
    expect(out).toContain('aria-label="Copy Kite symbol NIFTY26O1322550CE"');
    expect(out).not.toContain('NFO:NIFTY');
    expect(out).not.toContain('\u200b');
    // a bidi mark (e.g. pasted from a chat or a PDF) no longer hides the button or reaches the clipboard
    expect(html({ symbol: '\u200eNIFTY26OCT25000CE\u200f' })).toContain('>NIFTY26OCT25000CE</code>');
  });
  it('button labels are plain ASCII words (nothing that can turn into mojibake)', () => {
    for (const label of Object.values(COPY_LABEL)) expect(label).toMatch(/^[\x20-\x7e]+$/);
    expect(COPY_LABEL.manual).toBe('Copy failed - select and copy');   // says it failed and what to do
    expect(html({ symbol: 'NIFTY26OCTFUT', compact: true })).toContain('>Copy</button>');
  });
  it('renders nothing for a value that is not a symbol', () => {
    expect(html({ symbol: 'NIFTY 13th w OCT 22550 CE' })).toBe('');
    expect(html({ symbol: '' })).toBe('');
  });
});
