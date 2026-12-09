'use client';

import PageHeader from '@/components/ui/PageHeader';
import DeskView from '@/components/desk/DeskView';
import ChannelIdeas from '@/components/desk/ChannelIdeas';

// T-3266 (owner 8 Nov 2026; T-3633: the Desk is named Ideas): Ideas is one prepared read (GET /api/ideas/desk/view) drawn by a small page of its own
// (components/desk/DeskView.jsx); the old Desk and its ~18 reads are deleted.
// T-4299 (phone review 20 Nov 2026): the card sits BELOW the ideas, so the first phone screen leads with Act now / Watch.
// T-4238: the owner-only Channel ideas card (draws nothing when the watch is off or the viewer is not the owner).
export default function IdeasPage() {
  return (
    <main className="insight-embed-page ideas-full-bleed" data-testid="ideas-page" data-desk="view">
      <PageHeader title="Ideas" />
      <DeskView />
      <ChannelIdeas />
    </main>
  );
}
