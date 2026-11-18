// Owner 10 Nov 2026 (too many "?" on every page): a "?" stays only where a figure needs its source or rule; every other
// explanation (what a card is, how a control works) is one short line in the page's one help, "About this page" in the
// header's ? menu (components/CardGuide.jsx PageAbout). A page part says its lines here while it is drawn
// (components/ui/use-page-help.ts); the About dialog lists them under "Card guide". One store for the whole app, pure
// (no React, no DOM).

export type HelpLine = {title: string; help: string};
const parts = new Map<string, HelpLine[]>();   // part key -> [{title, help}]
const subs = new Set<() => void>();
let snapshot: HelpLine[] = [];

function publish() {
  const seen = new Set();
  snapshot = [...parts.values()].flat().filter(({title, help}) => {
    const key = `${title}\u0000${help}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  subs.forEach(fn => fn());
}

/** Set (or with an empty list, clear) the help lines of one page part. Lines without a title or help are dropped. */
export function setPageHelp(key: string, lines: ReadonlyArray<Partial<HelpLine> | null | undefined> | null | undefined): void {
  const clean = (lines || []).filter((l): l is HelpLine => Boolean(l && typeof l.title === 'string' && l.title && typeof l.help === 'string' && l.help))
    .map(({title, help}) => ({title, help}));
  if (!clean.length) { if (parts.delete(key)) publish(); return; }
  parts.set(key, clean);
  publish();
}

/** The help lines of the page parts drawn now, in the order the parts were drawn, a repeated line once. */
export function pageHelpLines(): HelpLine[] { return snapshot; }

/** Called after every change of the lines; returns the unsubscribe. */
export function subscribePageHelp(fn: () => void): () => void { subs.add(fn); return () => { subs.delete(fn); }; }
