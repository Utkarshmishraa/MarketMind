'use client';
// T-1607: the ONE writer of the browser tab's title. Three layers, the first set wins: the hidden-tab "(!)" flash of a
// CRITICAL alert (useGlobalAlerts, the tab that owns sound), a page's own title (the React Desk: "(N) Desk · MarketMind"
// with its CRITICAL count, desk-model.js composeTitle), then the page name (the shell, model.js tabTitle). Before, the shell
// saved and restored document.title around the flash, so a page that wrote its title meanwhile was overwritten. No storage.
const st = {base: 'MarketMind', page: null, flash: null};

const compose = () => st.flash || st.page || st.base;
function write() {
  if (typeof document === 'undefined') return;
  const t = compose();
  if (document.title !== t) document.title = t;
}

/** The shell's page name title (model.js tabTitle). */
export function setBaseTitle(title) { st.base = String(title || 'MarketMind'); write(); }
/** The page name title the shell set (a page composes its own title on it). */
export const baseTitle = () => st.base;
/** A page's own title while it is mounted (null = the page name again). */
export function setPageTitle(title) { st.page = title ? String(title) : null; write(); }
/** The "(!)" flash text while a CRITICAL alert waits in a hidden tab (null = stop). */
export function setTitleFlash(text) { st.flash = text ? String(text) : null; write(); }
export const titleFlashing = () => st.flash !== null;
