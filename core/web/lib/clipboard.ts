// T-386: copy plain text on every page, including browsers without the secure-context Clipboard API.
// navigator.clipboard exists only in secure contexts (HTTPS or localhost), like crypto.randomUUID (lib/uuid.ts, commit
// 5b3d17e). On the LAN page it is undefined, and the old Copy button then only SELECTED a visually hidden <code> and
// asked for Ctrl+C: nothing was written to the clipboard by the click, so a paste gave whatever was there before, or the
// rich-HTML flavour of a clipped, styled element. The fallback below writes the exact string through an off-screen
// <textarea> + document.execCommand('copy') inside the same click (a user gesture), so the clipboard holds plain text.

// Characters that paste as garbage or break a search box: zero-width, BOM, soft hyphen, bidi marks/embeddings/isolates.
const INVISIBLE = /[­؜᠎​-‏‪-‮⁠-⁤⁦-⁩﻿]/g;
const NBSP = /[   ]/g;

/** The plain text that goes on the clipboard: invisible/formatting characters removed, NBSP as space, edges trimmed. */
export function cleanCopyText(text: unknown): string {
  return String(text ?? '').replace(INVISIBLE, '').replace(NBSP, ' ').trim();
}

/**
 * Copy `text` to the clipboard as plain text (cleaned by cleanCopyText first).
 * `env`: injectable window/document (tests). -> which path copied it; rejects when neither could.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function copyPlainText(text: unknown, env: {win?: any; doc?: any} = {}): Promise<'clipboard' | 'execCommand'> {
  const win = env.win !== undefined ? env.win : (typeof window !== 'undefined' ? window : undefined);
  const doc = env.doc !== undefined ? env.doc : (typeof document !== 'undefined' ? document : undefined);
  const value = cleanCopyText(text);
  if (!value) throw new Error('Nothing to copy');
  // Run the synchronous fallback FIRST on an insecure page: execCommand must run inside the click's user gesture, and
  // an awaited promise would leave it.
  const secure = Boolean(win && win.isSecureContext);
  const api = win && win.navigator && win.navigator.clipboard;
  if (!secure || !api || typeof api.writeText !== 'function') {
    if (execCommandCopy(value, doc)) return 'execCommand';
    throw new Error('Copy is not available in this browser');
  }
  try {
    await api.writeText(value);
    return 'clipboard';
  } catch {
    if (execCommandCopy(value, doc)) return 'execCommand';
    throw new Error('Copy was refused by the browser');
  }
}

/** Synchronous textarea + execCommand('copy'). Restores the previous selection and focus. true when it copied. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function execCommandCopy(value: string, doc: any = typeof document !== 'undefined' ? document : undefined): boolean {
  if (!doc || typeof doc.createElement !== 'function' || typeof doc.execCommand !== 'function' || !doc.body) return false;
  const area = doc.createElement('textarea');
  area.value = value;
  area.setAttribute('readonly', '');
  area.setAttribute('aria-hidden', 'true');
  area.setAttribute('tabindex', '-1');
  // Off-screen but rendered (display:none or visibility:hidden would make the copy empty); 1px so iOS does not zoom.
  area.style.cssText = 'position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;font-size:16px;';
  const active = doc.activeElement;
  const selection = typeof doc.getSelection === 'function' ? doc.getSelection() : null;
  const ranges: Range[] = [];
  if (selection) for (let i = 0; i < selection.rangeCount; i += 1) ranges.push(selection.getRangeAt(i));
  doc.body.appendChild(area);
  let ok = false;
  try {
    area.focus();
    area.select();
    if (typeof area.setSelectionRange === 'function') area.setSelectionRange(0, value.length);
    ok = Boolean(doc.execCommand('copy'));
  } catch {
    ok = false;
  } finally {
    doc.body.removeChild(area);
    if (selection && typeof selection.removeAllRanges === 'function') {
      selection.removeAllRanges();
      ranges.forEach((range) => selection.addRange(range));
    }
    if (active && typeof active.focus === 'function') active.focus();
  }
  return ok;
}
