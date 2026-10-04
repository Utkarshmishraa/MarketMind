import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';

const ORCHESTRATOR_URL =
  process.env.NEXT_PUBLIC_ORCHESTRATOR_URL || 'http://127.0.0.1:8001';

export default function OrchestratorPage() {
  return (
    <main className="insight-embed-page">
      <PageHeader
        title="Orchestrator"
        meta="Approvals and trade monitoring · bought CE / PE only"
        actions={<IconButton icon="external" label="Open Orchestrator standalone" href={ORCHESTRATOR_URL} />}
      />
      <iframe
        className="insight-embed-frame"
        src={ORCHESTRATOR_URL}
        title="Market Orchestrator dashboard"
        loading="lazy"
        allow="autoplay"
      />
    </main>
  );
}
