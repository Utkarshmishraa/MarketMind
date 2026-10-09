'use client';

import { useEffect, useState } from 'react';
import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';
import { orchestratorDashboardUrl } from '@/lib/backend-transport';
import { PROBE_MS, probeOrchestrator, unreachableText } from '@/lib/orchestrator-frame';

export default function OrchestratorPage() {
  // T-231: on this PC the dashboard is still opened directly on :8001; over home Wi-Fi it is served through
  // this origin (/orchestrator-ui). Decided in the browser, so the frame is rendered after mount.
  const [url, setUrl] = useState('');
  useEffect(() => setUrl(orchestratorDashboardUrl(window.location)), []);
  // T-469: a failed health probe replaces the frame with a notice (time of the first failure), never a blank frame.
  const [downSince, setDownSince] = useState(null);
  useEffect(() => {
    // Two failed probes in a row (about a minute) before the frame is swapped: one slow answer must never unmount
    // and reload the live desk. `since` keeps the time of the FIRST failure of that run.
    let alive = true, since = null, firstFail = null, fails = 0;
    const probe = async () => {
      const ok = await probeOrchestrator();
      fails = ok ? 0 : fails + 1;
      firstFail = ok ? null : (firstFail || new Date());
      since = fails >= 2 ? firstFail : null;
      if (alive) setDownSince(since);
    };
    probe();
    const timer = setInterval(probe, PROBE_MS);
    return () => { alive = false; clearInterval(timer); };
  }, []);

  return (
    <main className="insight-embed-page">
      <PageHeader
        title="Orchestrator"
        purpose="Where trade ideas are checked by the rules and you decide. Look at Active trades first, then the approval queue. Nothing is placed for you."
        actions={url ? <IconButton icon="external" label="Open Orchestrator standalone" href={url} /> : null}
      />
      {downSince ? (
        <p className="insight-embed-down" role="alert">
          {unreachableText(downSince)}.{' '}
          {url ? <a href={url} target="_blank" rel="noreferrer">Open Orchestrator standalone</a> : null}
        </p>
      ) : url ? (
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
