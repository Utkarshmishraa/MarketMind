'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {useEffect, useState} from 'react';
import CardGuide from './CardGuide';

import { AIAD_URL } from '@/lib/aiad';

function NavLink({item, active, className}) {
  if (item.external) {
    return <a href={item.href} className={className} target="_blank" rel="noopener noreferrer">{item.label}</a>;
  }
  return <Link href={item.href} prefetch={true} aria-current={active ? 'page' : undefined} className={active ? `${className} active` : className}>{item.label}</Link>;
}

const NAV_GROUPS = [
  {
    label: 'Workspace',
    items: [
      { href: '/session', label: 'Session control' },
      { href: '/personal-trades', label: 'Personal trades' },
      { href: '/dashboard', label: 'Dashboard' },
      { href: '/insight', label: 'Market insights' },
      { href: '/orchestrator', label: 'Orchestrator' },
      { href: '/news', label: 'News' },
      { href: '/portfolio', label: 'Portfolio' },
    ],
  },
  {
    label: 'Research',
    items: [
      { href: '/backtesting', label: 'Research lab' },
      { href: '/chart', label: 'Live chart' },
    ],
  },
  {
    label: 'Platform',
    items: [
      { href: '/system', label: 'System links' },
      { href: '/settings', label: 'Settings' },
      { href: '/batches', label: 'Batch jobs' },
      { href: '/development', label: 'Development', localOnly:true },
    ],
  },
  {
    label: 'AI',
    // AI models, local AI runtime and research data are AIAD's responsibility (separate app, :3100).
    items: [
      { href: AIAD_URL, label: 'AI & Data (AIAD) ↗', external: true },
    ],
  },
];

const NAV_ITEMS = NAV_GROUPS.flatMap((group) => group.items);

export default function AppShell({ children }) {
  const pathname = usePathname();
  const [local,setLocal]=useState(false);
  useEffect(()=>setLocal(['localhost','127.0.0.1','[::1]'].includes(window.location.hostname)),[]);

  return (
    <div className={`app-shell viewport-layout ${pathname === '/orchestrator' ? 'orchestrator-layout' : ''}`}>
      <aside className="sidebar" aria-label="Primary">
        <Link className="sidebar-brand" href="/dashboard">Athena</Link>
        <div className="sidebar-sub">Market Intelligence</div>
        <nav className="sidebar-nav">
          {NAV_GROUPS.map((group) => (
            <div key={group.label} className="sidebar-group">
              <div className="sidebar-group-label">{group.label}</div>
              {group.items.filter(item=>!item.localOnly||local).map((item) => (
                <NavLink key={item.href} item={item} className="sidebar-link"
                  active={pathname === item.href || false} />
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-mode">
          <span aria-hidden="true" />
          Read-only · No live orders
        </div>
      </aside>

      <div className="app-content">
        <nav className="mobile-nav" aria-label="Primary mobile navigation">
          {NAV_ITEMS.filter(item=>!item.localOnly||local).map((item) => (
            <NavLink key={`m-${item.href}`} item={item} className="mobile-link"
              active={pathname === item.href || false} />
          ))}
        </nav>
        <div className="content-wrap">{children}</div>
        <CardGuide pathname={pathname} />
      </div>
    </div>
  );
}
