'use client';
// T-1398 (T-1394 sections 2 and 3.1): the page bar of the first draft, merged into the one header: the current page's
// tabs after a divider, plus at most one small page control. The shell renders it in the header from the page's tab
// list (components/shell/nav.js PAGE_TABS); it is never a second row. Presentation only.
import Link from 'next/link';
import type {ReactNode} from 'react';

export interface PageTab { href: string; label: string; active?: boolean; title?: string; held?: boolean }

export default function PageBar({tabs = [], control = null, label = 'This page'}: {tabs?: PageTab[]; control?: ReactNode; label?: string}) {
  if (tabs.length < 2 && !control) return null;   // one tab is the page itself: nothing to switch
  return (<>
    <nav className="ui-tabs" aria-label={label} data-testid="page-tabs">
      {tabs.length > 1 ? tabs.map((tab) => (tab.held
        // T-1953: a tab held while the viewer's role is unknown keeps its space (no shift when it appears) but shows nothing
        ? <span key={tab.href} className="ui-tab" data-held="role" aria-hidden="true" aria-current={tab.active ? 'page' : undefined}>{tab.label}</span>
        : <Link key={tab.href} href={tab.href} prefetch={false} className="ui-tab" aria-current={tab.active ? 'page' : undefined} title={tab.title}>{tab.label}</Link>
      )) : null}
      {control ? <span className="ui-tabs-ctl">{control}</span> : null}
    </nav>
  </>);
}

export {PageBar};
