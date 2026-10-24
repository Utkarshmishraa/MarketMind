'use client';

import { useEffect, useState } from 'react';
import dynamic from 'next/dynamic';
import PageHeader from '@/components/ui/PageHeader';

// T-1645 switch-over (owner 24 Oct 2026: "dont wait for monday retire and delete old screen now"): the Desk is the React
// Desk; the old framed Desk (the Orchestrator's own page in an iframe) is deleted.
// T-1655: the Desk's code (about 148 KB gzip) is its own chunk, loaded in the browser after the page's first paint (the
// server render, and the first client render, is its loading line).
const DeskApp = dynamic(() => import('@/components/desk/DeskApp'), {ssr: false,
  loading: () => <p role="status" data-testid="desk-loading">Loading the Desk…</p>});

export default function OrchestratorPage() {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  return (
    <main className="insight-embed-page orchestrator-full-bleed" data-testid="orchestrator-desk-page" data-desk="new">
      <PageHeader title="Desk" />
      {mounted ? <DeskApp /> : <p role="status" data-testid="desk-loading">Loading the Desk…</p>}
    </main>
  );
}
