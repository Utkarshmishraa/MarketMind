'use client';

import PageHeader from '@/components/ui/PageHeader';
import DeskView from '@/components/desk/DeskView';

// T-3266 (owner 8 Nov 2026): the Desk is one prepared read (GET /api/ideas/desk/view) drawn by a small page of its own
// (components/desk/DeskView.jsx); the old Desk and its ~18 reads are deleted.
export default function OrchestratorPage() {
  return (
    <main className="insight-embed-page orchestrator-full-bleed" data-testid="orchestrator-desk-page" data-desk="view">
      <PageHeader title="Desk" />
      <DeskView />
    </main>
  );
}
