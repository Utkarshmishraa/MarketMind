'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import PageHeader from '@/components/ui/PageHeader';
import { orchestratorDashboardUrl } from '@/lib/backend-transport';
import { PROBE_MS, probeOrchestrator, unreachableText } from '@/lib/orchestrator-frame';
import { ALERT_FOCUS_EVENT, focusFromSearch } from '@/components/alerts-global/alert-count';
import {useLiveQuery} from '@/lib/use-live-query';

export default function OrchestratorPage() {
  // Keep a gesture that arrives before the lazy frame loads; deliver it once after its receiver can listen.
  const frameRef = useRef(null);
  const gestureSeen = useRef(false), frameReady = useRef(false), gestureSent = useRef(false);
  const forwardGesture = useCallback(() => {
    const target = frameRef.current?.contentWindow;
    if (!gestureSeen.current || !frameReady.current || gestureSent.current || !target) return;
    target.postMessage({mm: 'shell-gesture', v: 1}, window.location.origin);
    gestureSent.current = true;
  }, []);
  // T-1261: the Alerts button's focus request (?focus= on arrival, or its click event while this page is open) is posted
  // to the Desk frame once it can listen; the Desk selects, scrolls to and flashes that card.
  const pendingFocus = useRef(null);
  const forwardFocus = useCallback(() => {
    const target = frameRef.current?.contentWindow;
    if (!pendingFocus.current || !frameReady.current || !target) return;
    target.postMessage({mm: 'shell-focus', v: 1, id: pendingFocus.current}, window.location.origin);
    pendingFocus.current = null;
  }, []);
  useEffect(() => {
    pendingFocus.current = focusFromSearch(window.location.search);
    forwardFocus();
    const onFocus = (ev) => { pendingFocus.current = String(ev?.detail?.id || 'latest'); forwardFocus(); };
    window.addEventListener(ALERT_FOCUS_EVENT, onFocus);
    return () => window.removeEventListener(ALERT_FOCUS_EVENT, onFocus);
  }, [forwardFocus]);
  useEffect(() => {
    const events = ['pointerdown', 'keydown'];
    const remove = () => events.forEach(type => document.removeEventListener(type, onGesture, true));
    const onGesture = () => {
      gestureSeen.current = true;
      forwardGesture();
      remove();
    };
    // T-803 RECURRING: a gesture made before hydration was kept by the root layout's head script (window.__mmGesture).
    if (window.__mmGesture) { onGesture(); return remove; }
    events.forEach(type => document.addEventListener(type, onGesture, true));
    return remove;
  }, [forwardGesture]);

  // The desk is direct on loopback and served through this origin when reached over Tailscale.
  const [url, setUrl] = useState('');
  useEffect(() => setUrl(orchestratorDashboardUrl(window.location)), []);
  // T-469: a failed health probe replaces the frame with a notice (time of the first failure), never a blank frame.
  const [downSince, setDownSince] = useState(null);
  const failures = useRef({count: 0, first: null});
  const probe = useLiveQuery({key: ['orchestrator-probe'], queryFn: () => probeOrchestrator(), intervalMs: PROBE_MS});
  useEffect(() => {
    // Two failed probes in a row (about a minute) before the frame is swapped: one slow answer must never unmount
    // and reload the live desk. `since` keeps the time of the FIRST failure of that run.
    if (!probe.updatedAt) return;
    const run = failures.current;
    run.count = probe.data ? 0 : run.count + 1;
    run.first = probe.data ? null : (run.first || new Date(probe.updatedAt));
    setDownSince(run.count >= 2 ? run.first : null);
  }, [probe.updatedAt, probe.data]);

  return (
    <main className="insight-embed-page orchestrator-full-bleed" data-testid="orchestrator-frame-page">
      <PageHeader title="Desk" />
      {url ? <a className="orchestrator-standalone-link" href={url} target="_blank" rel="noreferrer">Open Orchestrator standalone</a> : null}
      {downSince ? (
        <p className="insight-embed-down" role="alert">
          {unreachableText(downSince)}.{' '}
          {url ? <a href={url} target="_blank" rel="noreferrer">Open Orchestrator standalone</a> : null}
        </p>
      ) : url ? (
        <iframe
          ref={frameRef}
          onLoad={() => { frameReady.current = true; forwardGesture(); forwardFocus(); }}
          className="insight-embed-frame"
          src={url}
          title="Market Orchestrator dashboard"
          /* T-864: no loading="lazy". The Desk is this page's main content; a lazy frame stayed about:blank (a black
             content area) whenever the browser treated the tab as not visible, until something scrolled or refocused it. */
          allow="autoplay"
        />
      ) : null}
    </main>
  );
}
