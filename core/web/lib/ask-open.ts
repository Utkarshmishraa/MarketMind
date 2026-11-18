// T-2450 / T-2524: what opens the one Ask MarketMind panel, apart from its model (lib/ask-marketmind.js): the event a
// page sends, the page's subject from the query and the symbol shape. The shell's launcher (components/ask/AskLauncher)
// reads only this file on every page; the panel and its model load on the first use. Pure, no imports.

export const ASK_EVENT = 'mm:ask';          // window.dispatchEvent(new CustomEvent(ASK_EVENT, {detail: {symbol}}))
export const SYMBOL = /^[A-Z0-9&_.-]{1,30}$/;

/** The page's subject: ?symbol= (or ?instrument=), upper-cased, else null. */
export function symbolFromSearch(search: unknown): string | null {
  const params = new URLSearchParams(String(search || '').replace(/^\?/, ''));
  const raw = String(params.get('symbol') || params.get('instrument') || '').trim().toUpperCase();
  return SYMBOL.test(raw) ? raw : null;
}

/** A page's "Ask about this": opens the one Ask panel (mounted by the shell) with that page's symbol. */
export function openAsk(symbol?: string | null): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(ASK_EVENT, {detail: {symbol: symbol || null}}));
}
