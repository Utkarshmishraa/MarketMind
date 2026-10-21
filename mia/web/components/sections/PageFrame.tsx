'use client';
import { useEffect } from 'react';
import type { ReactNode } from 'react';
import SectionDeck from '../SectionDeck';
import PageHeader, { PageAbout } from '../ui/PageHeader';
import { markRefreshed, useMiaRefresh } from '@/lib/mia-refresh';

type PageFrameProps = {
  title: string;
  lastUpdated?: Date | null;
  onRefresh?: () => void;
  actions?: ReactNode;
  purpose?: ReactNode;
  /** Label (or the start of it) of the section tab to open first; that tab is also listed first. */
  initialSection?: string;
  /** Optional page-scoped class for a page-owned layout. */
  className?: string;
  children: ReactNode;
};

// 6 Oct (layered header): the page name, the clock and the ONE refresh control live in the app header. The frame
// subscribes `onRefresh` to the header's 'mia-refresh' event and reports `lastUpdated` back ("refreshed 15 s ago"),
// so pages no longer show their own refresh button or "Updated ..." stamp. Section tabs form header layer 3.
export default function PageFrame({ title, lastUpdated, onRefresh, actions, purpose, initialSection, className, children }: PageFrameProps) {
  useMiaRefresh(() => { if (onRefresh) onRefresh(); });
  const stamp = lastUpdated instanceof Date ? lastUpdated.getTime() : null;
  useEffect(() => { if (stamp) markRefreshed(stamp); }, [stamp]);
  return (
    <main className={`container framed-workspace ${className || ''}`}>
      <PageHeader title={title} actions={actions} />
      <SectionDeck initial={initialSection} aside={purpose ? <PageAbout>{purpose}</PageAbout> : null}>{children}</SectionDeck>
    </main>
  );
}
