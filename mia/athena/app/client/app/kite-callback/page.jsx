'use client';

import { useEffect, useState } from 'react';
import { completeKiteWithSavedSecret, getKiteStatus } from '@/lib/api-client';
import { consumeRequestToken } from './consume';
import { CALLBACK_TEXT, CallbackView } from './CallbackView';

/**
 * Kite OAuth callback page. Zerodha redirects here after login, to the redirect URL registered on the Kite developer
 * app (shown in Settings from this machine's configuration, never typed into the code).
 *
 * T-083: the connection is completed with the API key and secret Athena saved server-side.
 * T-397 must-fix 2: the one-time request token is read once, removed from the address bar at once, kept only in this
 * effect's memory and posted to Athena in a request BODY. It is never rendered, copied, stored or pasted: on failure
 * the page offers "Open Kite login again" with the error (a request token lives only a few minutes anyway).
 * Over the home Wi-Fi the gateway refuses this page and every Kite route (lib/web-access.mjs).
 */
export default function KiteCallbackPage() {
  // phase: reading | connecting | success | failed | none
  const [phase, setPhase] = useState('reading');
  const [message, setMessage] = useState('');
  const [redirectCount, setRedirectCount] = useState(null);

  useEffect(() => {
    let cancelled = false;
    let interval = null;
    // Read and strip in the same tick, before any request leaves this page.
    const { token, status } = consumeRequestToken(window);

    const run = async () => {
      if (!token) {
        setPhase('none');
        setMessage(status === 'error' ? CALLBACK_TEXT.cancelled : CALLBACK_TEXT.noToken);
        return;
      }
      let ok = false;
      let msg = '';
      try {
        const current = await getKiteStatus();
        if (current?.connected && !current?.tokenExpired) {
          ok = true;
          msg = 'Kite is already connected.';
        }
      } catch { /* status unreadable: try to complete */ }
      if (!ok) {
        if (!cancelled) setPhase('connecting');
        try {
          await completeKiteWithSavedSecret(token);
          ok = true;
          // No user ID or name here: Settings shows the masked account.
          msg = 'Kite connected. The request token was used once and discarded.';
        } catch (err) {
          msg = err?.message || 'Kite did not accept the login.';
        }
      }
      if (cancelled) return;
      setPhase(ok ? 'success' : 'failed');
      setMessage(msg);
      // Result message only (no key, secret or token) so an open Settings tab can show it.
      try { localStorage.setItem('kite_oauth_result', JSON.stringify({ ok, message: msg })); } catch { /* optional */ }
      if (!ok) return;
      let count = 3;
      setRedirectCount(count);
      interval = setInterval(() => {
        count -= 1;
        if (count <= 0) {
          clearInterval(interval);
          window.location.replace('/settings');
        } else {
          setRedirectCount(count);
        }
      }, 1000);
    };

    run();
    return () => {
      cancelled = true;
      if (interval) clearInterval(interval);
    };
  }, []);

  return <CallbackView phase={phase} message={message} redirectCount={redirectCount} />;
}
