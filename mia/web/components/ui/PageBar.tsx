'use client';
// T-1398 (T-1394 sections 2 and 3.1): the page bar of the first draft, merged into the one header: the current page's
// tabs after a divider, plus at most one small page control. The shell renders it in the header from the page's tab
// list (components/shell/nav.js PAGE_TABS); it is never a second row. Presentation only.
import Link from 'next/link';
import type {ReactNode} from 'react';

export interface PageTab { href: string; label: string; active?: boolean; title?: string }

export default function PageBar({tabs = [], control = null, label = 'This page', updated = ''}: {tabs?: PageTab[]; control?: ReactNode; label?: string; updated?: string}) {
  // T-1445: the one quiet "Updated HH:MM" of the page (the minute of its last read), so a trader can still tell it is live
  const stamp = updated ? <span className="ui-updated" data-testid="page-updated" title="When this page last read its data">Updated {updated}</span> : null;
  if (tabs.length < 2 && !control) return stamp;   // one tab is the page itself: nothing to switch
  return (<>
    <nav className="ui-tabs" aria-label={label} data-testid="page-tabs">
      {tabs.length > 1 ? tabs.map((tab) => (
        <Link key={tab.href} href={tab.href} prefetch={false} className="ui-tab" aria-current={tab.active ? 'page' : undefined} title={tab.title}>{tab.label}</Link>
      )) : null}
      {control ? <span className="ui-tabs-ctl">{control}</span> : null}
    </nav>
    {stamp}
  </>);
}

export {PageBar};
