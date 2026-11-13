'use client';

import { useEffect, useState } from 'react';
import { completeKiteWithSavedSecret, getKiteStatus } from '@/lib/api-client';
import { consumeRequestToken } from './consume';
import { CALLBACK_TEXT, CallbackView, failedMessage } from './CallbackView';

/**
 * Kite OAuth callback page. Zerodha redirects here after login, to the redirect URL registered on the Kite developer
 * app (shown in Settings from this machine's configuration, never typed into the code).
 *
 * T-083: the connection is completed with the API key and secret the server saved server-side.
 * T-397 must-fix 2: the one-time request token is read once, removed from the address bar at once, kept only in this
 * effect's memory and posted to the server in a request BODY. It is never rendered, copied, stored or pasted: on failure
 * the page offers "Open Kite login again" with the error (a request token lives only a few minutes anyway).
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
    // T-3313: `account` names a second Kite account (its own app and session); '' = the primary account, as before
    const { token, status, account } = consumeRequestToken(window);

    const run = async () => {
      if (!token) {
        setPhase('none');
        setMessage(status === 'error' ? CALLBACK_TEXT.cancelled : CALLBACK_TEXT.noToken);
        return;
      }
      let ok = false;
      let msg = '';
      // T-3539: an unavailable status (connected null) is not "not connected": try to complete, and say so on failure
      const current = await getKiteStatus(account);
      if (current.connected === true && !current.tokenExpired) {
        ok = true;
        msg = 'Kite is already connected.';
      }
      if (!ok) {
        if (!cancelled) setPhase('connecting');
        try {
          await completeKiteWithSavedSecret(token, account);
          ok = true;
          // No user ID or name here: Settings shows the masked account.
          msg = 'Kite connected. The request token was used once and discarded.';
        } catch (err) {
          msg = failedMessage(err?.message, current);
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
          window.location.replace('/system');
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
