'use client';

import { useEffect, useState } from 'react';
import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';
import { orchestratorDashboardUrl } from '@/lib/backend-transport';

export default function OrchestratorPage() {
  // T-231: on this PC the dashboard is still opened directly on :8001; over home Wi-Fi it is served through
  // this origin (/orchestrator-ui). Decided in the browser, so the frame is rendered after mount.
  const [url, setUrl] = useState('');
  useEffect(() => setUrl(orchestratorDashboardUrl(window.location)), []);

  return (
    <main className="insight-embed-page">
      <PageHeader
        title="Orchestrator"
        purpose="Where trade ideas are checked and approved. Look at Active trades first, then the approval queue."
        actions={url ? <IconButton icon="external" label="Open Orchestrator standalone" href={url} /> : null}
      />
      {url ? (
        <iframe
          className="insight-embed-frame"
          src={url}
          title="Market Orchestrator dashboard"
          loading="lazy"
          allow="autoplay"
        />
      ) : null}
    </main>
  );
}
