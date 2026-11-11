// Owner 10 Nov 2026 (too many "?" on every page): a "?" stays only where a figure needs its source or rule; every other
// explanation (what a card is, how a control works) is one short line in the page's one help, "About this page" in the
// header's ? menu (components/CardGuide.jsx PageAbout). A page part says its lines here while it is drawn; the About
// dialog lists them under "Card guide". One store for the whole app, no copies per page.
import {useEffect, useSyncExternalStore} from 'react';

const parts = new Map();   // part key -> [{title, help}]
const subs = new Set();
let snapshot = [];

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
export function setPageHelp(key, lines) {
  const clean = (lines || []).filter(l => l && typeof l.title === 'string' && l.title && typeof l.help === 'string' && l.help)
    .map(({title, help}) => ({title, help}));
  if (!clean.length) { if (parts.delete(key)) publish(); return; }
  parts.set(key, clean);
  publish();
}

/** The help lines of the page parts drawn now, in the order the parts were drawn. */
export function pageHelpLines() { return snapshot; }

function subscribe(fn) { subs.add(fn); return () => { subs.delete(fn); }; }

/** The page's help lines, live (the About dialog). Effects never run on the server, so its store is empty there and the
 *  same reader serves both snapshots. */
export function usePageHelp() {
  return useSyncExternalStore(subscribe, pageHelpLines, pageHelpLines);
}

/** A page part's help lines, said while the part is drawn and taken back when it goes. `key` is stable per part. */
export function usePageHelpLines(key, lines) {
  const sig = JSON.stringify((lines || []).map(l => [l?.title, l?.help]));
  useEffect(() => {
    setPageHelp(key, JSON.parse(sig).map(([title, help]) => ({title, help})));
    return () => setPageHelp(key, []);
  }, [key, sig]);
}
