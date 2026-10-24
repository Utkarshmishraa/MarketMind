'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import PageHeader from '@/components/ui/PageHeader';
import { orchestratorDashboardUrl } from '@/lib/backend-transport';
import { PROBE_MS, probeOrchestrator, unreachableText } from '@/lib/orchestrator-frame';
import { ALERT_FOCUS_EVENT, focusFromSearch } from '@/components/alerts-global/alert-count';
import {useLiveQuery} from '@/lib/use-live-query';
import {markRefreshed, useMiaRefresh} from '@/lib/mia-refresh';
import {useContractQuickView} from '@/components/chart/quick-view-context';
import {deskChoice, saveNewDesk, savedNewDesk} from '@/components/desk/desk-switch';

// T-1574 (owner 24 Oct 2026): the React Desk is tried behind a switch. /orchestrator keeps the framed Desk by default;
// ?desk=new, or the saved choice ("Open the new Desk by default" on the new Desk), shows the React Desk; ?desk=old and
// "Back to the current Desk" show the framed one. The first render is the framed Desk (the server render too); the choice
// read in the first effect replaces it in the same commit as the frame's own first effect, so a new-Desk visit never loads
// the frame.
// T-1655: the React Desk's code (about 148 KB gzip) loads only when it is shown, never on a framed-Desk visit.
const DeskApp = dynamic(() => import('@/components/desk/DeskApp'), {ssr: false,
  loading: () => <p role="status" data-testid="desk-loading">Loading the Desk…</p>});

export default function OrchestratorPage() {
  const [choice, setChoice] = useState('old');
  useEffect(() => setChoice(deskChoice(window.location.search, savedNewDesk())), []);
  if (choice === 'new') {
    const backToOld = () => {
      saveNewDesk(false);
      const u = new URL(window.location.href); u.searchParams.delete('desk'); window.history.replaceState(null, '', u);
      setChoice('old');
    };
    return (
      <main className="insight-embed-page orchestrator-full-bleed" data-testid="orchestrator-desk-page" data-desk="new">
        <PageHeader title="Desk" />
        <DeskApp onUseOld={backToOld} onSaveNew={on => saveNewDesk(on)} savedNew={savedNewDesk()} />
      </main>
    );
  }
  return <FramedDesk />;
}

function FramedDesk() {
  // Keep a gesture that arrives before the lazy frame loads; deliver it once after its receiver can listen.
  const frameRef = useRef(null);
  const {open: openQuickView} = useContractQuickView();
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

  // T-1401 (owner 23 Oct: the Desk lives only in this shell): the header's one Refresh reaches the Desk frame, and the
  // Desk's answer ("refreshed at") sets the header's refreshed time; the Desk has no refresh control of its own.
  useMiaRefresh(() => { frameRef.current?.contentWindow?.postMessage({mm: 'shell-refresh', v: 1}, window.location.origin); });
  useEffect(() => {
    const onMessage = (ev) => {
      if (ev.origin !== window.location.origin || ev.source !== frameRef.current?.contentWindow) return;
      if (ev.data && ev.data.mm === 'desk-refreshed' && Number.isFinite(Number(ev.data.at))) markRefreshed(Number(ev.data.at));
      // T-1475: the Desk's "Quick view" opens the shell's one Contract quick view (the Desk draws no drawer of its own);
      // on close, focus returns to the frame and the Desk puts it back on the button that asked
      if (ev.data && ev.data.mm === 'desk-quick-view' && ev.data.v === 1) {
        openQuickView(ev.data.contract, {onClosed: () => frameRef.current?.contentWindow?.postMessage({mm: 'shell-quick-view-closed', v: 1}, window.location.origin)});
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [openQuickView]);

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
      {downSince ? (
        <p className="insight-embed-down" role="alert">{unreachableText(downSince)}.</p>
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
