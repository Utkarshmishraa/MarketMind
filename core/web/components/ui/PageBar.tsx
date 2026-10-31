'use client';
// T-1398 (T-1394 sections 2 and 3.1): the page bar of the first draft, merged into the one header: the current page's
// tabs after a divider, plus at most one small page control. The shell renders it in the header from the page's tab
// list (components/shell/nav.js PAGE_TABS); it is never a second row. Presentation only.
// T-2574: the tabs that do not fit (nav.js foldTabs, layout.json header.tabChars) are links in a More menu at the end
// (the one popover, components/ui/Popover); the open tab is never folded.
import Link from 'next/link';
import type {ReactNode} from 'react';
import Popover from './Popover';

export interface PageTab { href: string; label: string; active?: boolean; title?: string; held?: boolean }

export default function PageBar({tabs = [], more = [], control = null, label = 'This page'}: {tabs?: PageTab[]; more?: PageTab[]; control?: ReactNode; label?: string}) {
  if (tabs.length + more.length < 2 && !control) return null;   // one tab is the page itself: nothing to switch
  const named = more.filter((t) => !t.held).map((t) => t.label);
  return (<>
    <nav className="ui-tabs" aria-label={label} data-testid="page-tabs">
      {tabs.length + more.length > 1 ? tabs.map((tab) => (tab.held
        // T-1953: a tab held while the viewer's role is unknown keeps its space (no shift when it appears) but shows nothing
        ? <span key={tab.href} className="ui-tab" data-held="role" aria-hidden="true" aria-current={tab.active ? 'page' : undefined}>{tab.label}</span>
        : <Link key={tab.href} href={tab.href} prefetch={false} className="ui-tab" aria-current={tab.active ? 'page' : undefined} title={tab.title}>{tab.label}</Link>
      )) : null}
      {more.length ? (
        <Popover label={`More tabs: ${named.join(', ')}`} title={named.join(' · ')} trigger={<>More ▾</>}
          triggerClassName="ui-tab ui-tab-more" panelClassName="ui-tab-menu" wrapClassName="ui-tab-more-wrap" id="page-tabs-more" role="menu" align="end" width={240}
          triggerProps={{'data-testid': 'page-tabs-more', 'aria-haspopup': 'menu'}}>
          {(close: () => void) => more.map((tab) => (tab.held ? null
            : <Link key={tab.href} href={tab.href} prefetch={false} role="menuitem" title={tab.title} onClick={close}>{tab.label}</Link>))}
        </Popover>
      ) : null}
      {control ? <span className="ui-tabs-ctl">{control}</span> : null}
    </nav>
  </>);
}

export {PageBar};
