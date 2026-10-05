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
      // localOnly: AIAD (:3100) is not offered over home Wi-Fi (T-231), only on this PC.
      { href: AIAD_URL, label: 'AI & Data (AIAD) ↗', external: true, localOnly: true },
    ],
  },
];

const NAV_ITEMS = NAV_GROUPS.flatMap((group) => group.items);

export default function AppShell({ children }) {
  const pathname = usePathname();
  const [local,setLocal]=useState(null);   // null until known: no Log out flash on this PC
  useEffect(()=>setLocal(['localhost','127.0.0.1','[::1]'].includes(window.location.hostname)),[]);
  // T-231: the login screen stands alone; a phone on the home Wi-Fi gets a Log out control.
  if (pathname === '/login') return <>{children}</>;
  const logout = async () => {
    await fetch('/api/web-access/logout', { method: 'POST', cache: 'no-store' }).catch(() => null);
    window.location.replace('/login');
  };

  return (
    <div className={`app-shell viewport-layout ${pathname === '/orchestrator' ? 'orchestrator-layout' : ''}`}>
      <aside className="sidebar" aria-label="Primary">
        <Link className="sidebar-brand" href="/dashboard">Athena</Link>
        <div className="sidebar-sub">Market Intelligence</div>
        <nav className="sidebar-nav">
          {NAV_GROUPS.map((group) => ({group, items: group.items.filter(item=>!item.localOnly||local)}))
            .filter(({items}) => items.length > 0)   /* no empty group header (the AI group is local-only) */
            .map(({group, items}) => (
            <div key={group.label} className="sidebar-group">
              <div className="sidebar-group-label">{group.label}</div>
              {items.map((item) => (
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
        {local === false ? <button type="button" className="sidebar-link logout-link" onClick={logout}>Log out</button> : null}
      </aside>

      <div className="app-content">
        <nav className="mobile-nav" aria-label="Primary mobile navigation">
          {NAV_ITEMS.filter(item=>!item.localOnly||local).map((item) => (
            <NavLink key={`m-${item.href}`} item={item} className="mobile-link"
              active={pathname === item.href || false} />
          ))}
          {local === false ? <button type="button" className="mobile-link logout-link" onClick={logout}>Log out</button> : null}
        </nav>
        <div className="content-wrap">{children}</div>
        <CardGuide pathname={pathname} />
      </div>
    </div>
  );
}
