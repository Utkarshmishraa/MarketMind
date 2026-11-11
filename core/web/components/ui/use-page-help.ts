// Owner 10 Nov 2026 (too many "?"): the React side of the page's one help store (lib/ui-core/page-help.js): a page part
// says its one-line explanations while it is drawn; About this page lists them.
import {useEffect, useSyncExternalStore} from 'react';
import {pageHelpLines, setPageHelp, subscribePageHelp} from '@/lib/ui-core/page-help.js';

export type PageHelpLine = {title: string; help: string};

/** The page's help lines, live (the About dialog). Effects never run on the server, so the store is empty there and
 *  the same reader serves both snapshots. */
export function usePageHelp(): PageHelpLine[] {
  return useSyncExternalStore(subscribePageHelp, pageHelpLines, pageHelpLines);
}

/** A page part's help lines, said while the part is drawn and taken back when it goes. `key` is stable per part. */
export function usePageHelpLines(key: string, lines: PageHelpLine[]) {
  const sig = JSON.stringify(lines.map((l) => [l.title, l.help]));
  useEffect(() => {
    setPageHelp(key, (JSON.parse(sig) as [string, string][]).map(([title, help]) => ({title, help})));
    return () => setPageHelp(key, []);
  }, [key, sig]);
}
