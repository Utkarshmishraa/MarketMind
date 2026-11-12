import {AiPage} from '@/components/ai/AiPage';

// T-3409 (owner 12 Nov 2026 21:05: "AI should be a separate page not inside system"): the AI page. The old System › AI
// address (/system?tab=ai) and News › Knowledge (/news?tab=knowledge) land here.
export default function AiRoute() {
  return <AiPage />;
}
