'use client';

import { useEffect, useState } from 'react';
import { completeKiteWithSavedSecret, connectKiteAccount, getKiteStatus } from '@/lib/api-client';

/**
 * Kite OAuth callback page.
 * Zerodha redirects here after login:
 *   http://localhost:3000/kite-callback?request_token=XXX&action=login&status=success
 *
 * This page extracts the token and shows it prominently so the user can paste
 * it into Settings → Zerodha API Connection → Complete Connection.
 */
export default function KiteCallbackPage() {
  const [token, setToken] = useState('');
  const [status, setStatus] = useState('');
  const [parsed, setParsed] = useState(false);
  const [copied, setCopied] = useState(false);
  const [redirectCount, setRedirectCount] = useState(null);
  const [autoState, setAutoState] = useState('idle'); // idle|connecting|success|failed
  const [autoMsg, setAutoMsg] = useState('');

  useEffect(() => {
    let cancelled = false;
    let interval = null;

    const run = async () => {
      const url = new URL(window.location.href);
      const params = new URLSearchParams(url.search || "");
      // Some auth flows append params in hash fragment.
      const hashParams = new URLSearchParams((url.hash || "").replace(/^#/, ""));
      const t = params.get('request_token') || hashParams.get('request_token') || '';
      const s = params.get('status') || hashParams.get('status') || '';
      setToken(t);
      setStatus(s);
      setParsed(true);

      if (t) {
        const savedApiKey = localStorage.getItem('kite_pending_apiKey') || '';
        const savedApiSecret = localStorage.getItem('kite_pending_apiSecret') || '';
        // Persist for autofill on the settings page.
        // localStorage is shared across tabs so the already-open settings tab
        // receives the value via its 'storage' event listener.
        localStorage.setItem('kite_pending_requestToken', t);

        try {
          const status = await getKiteStatus();
          if (status?.connected) {
            setAutoState('success');
            setAutoMsg('Kite is already connected.');
            localStorage.setItem('kite_oauth_result', JSON.stringify({
              ok: true,
              message: 'Kite is already connected.',
            }));
            localStorage.removeItem('kite_pending_requestToken');
            localStorage.removeItem('kite_oauth_in_progress');
          }
        } catch {}

        // Try to complete connection automatically if API key + secret are available.
        if (localStorage.getItem('kite_oauth_in_progress') === '1') {
          try {
            setAutoState('connecting');
            const result = await completeKiteWithSavedSecret(t.trim());
            if (!cancelled) {
              setAutoState('success');
              setAutoMsg(`Connected as ${result.user_name || result.user_id || 'Kite user'}.`);
            }
            localStorage.setItem('kite_oauth_result', JSON.stringify({
              ok: true,
              message: `Connected as ${result.user_name || result.user_id || 'Kite user'}.`,
            }));
            localStorage.removeItem('kite_pending_requestToken');
            localStorage.removeItem('kite_oauth_in_progress');
          } catch (savedErr) {
            // Fallback for older sessions where secret is only in local storage.
            if (savedApiKey && savedApiSecret) {
              setAutoState('connecting');
              try {
                const result = await connectKiteAccount({
                  api_key: savedApiKey.trim(),
                  api_secret: savedApiSecret.trim(),
                  request_token: t.trim(),
                });
                if (!cancelled) {
                  setAutoState('success');
                  setAutoMsg(`Connected as ${result.user_name || result.user_id || 'Kite user'}.`);
                }
                localStorage.setItem('kite_oauth_result', JSON.stringify({
                  ok: true,
                  message: `Connected as ${result.user_name || result.user_id || 'Kite user'}.`,
                }));
                localStorage.removeItem('kite_pending_apiSecret');
                localStorage.removeItem('kite_pending_requestToken');
                localStorage.removeItem('kite_oauth_in_progress');
              } catch (ex) {
                const msg = ex?.message || 'Automatic connection failed. Please complete manually in Settings.';
                if (!cancelled) {
                  setAutoState('failed');
                  setAutoMsg(msg);
                }
                localStorage.setItem('kite_oauth_result', JSON.stringify({ ok: false, message: msg }));
              }
            } else {
              const msg = savedErr?.message || 'Automatic connection failed. Please complete manually in Settings.';
              if (!cancelled) {
                setAutoState('failed');
                setAutoMsg(msg);
              }
              localStorage.setItem('kite_oauth_result', JSON.stringify({ ok: false, message: msg }));
            }
          }
        }

        // Auto-redirect countdown
        let count = 3;
        setRedirectCount(count);
        interval = setInterval(() => {
          count -= 1;
          if (count <= 0) {
            clearInterval(interval);
            window.location.href = '/settings';
          } else {
            setRedirectCount(count);
          }
        }, 1000);
      }
    };

    run();
    return () => {
      cancelled = true;
      if (interval) clearInterval(interval);
    };
  }, []);

  const copy = () => {
    if (!token) return;
    navigator.clipboard.writeText(token).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  const mono = { fontFamily: "'IBM Plex Mono', monospace" };

  if (!parsed) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#0b0f0d' }}>
        <div style={{ maxWidth: 440, padding: 32, textAlign: 'center', color: '#97b6a8' }}>
          <div style={{ fontSize: 16, fontWeight: 600, color: '#d2e9da', marginBottom: 8 }}>Processing Kite callback…</div>
        </div>
      </div>
    );
  }

  if (!token && status !== 'success') {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#0b0f0d' }}>
        <div style={{ maxWidth: 440, padding: 32, textAlign: 'center', color: '#97b6a8' }}>
          <div style={{ fontSize: 32, marginBottom: 12 }}>⚠</div>
          <div style={{ fontSize: 16, fontWeight: 600, color: '#d2e9da', marginBottom: 8 }}>
            {status === 'error' ? 'Kite login failed' : 'No request token found'}
          </div>
          <div style={{ fontSize: 13, lineHeight: 1.6, marginBottom: 20 }}>
            {status === 'error'
              ? 'The Kite login was cancelled or returned an error. Please try again from Settings.'
              : 'This page is the callback handler for Zerodha Kite OAuth. It should only be opened by Kite after you log in.'}
          </div>
          <a href="/settings" style={{ padding: '9px 20px', borderRadius: 8, background: '#387ed1', color: '#fff', textDecoration: 'none', fontWeight: 700, fontSize: 13 }}>
            Back to Settings
          </a>
        </div>
      </div>
    );
  }

  return (
    <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#0b0f0d', padding: 20 }}>
      <div style={{ maxWidth: 520, width: '100%', borderRadius: 16, border: '1px solid rgba(24,137,79,0.4)', background: 'rgba(24,137,79,0.06)', padding: 32 }}>
        <div style={{ fontSize: 36, textAlign: 'center', marginBottom: 12 }}>✅</div>
        <h1 style={{ textAlign: 'center', fontSize: 20, fontWeight: 700, color: '#d2e9da', marginBottom: 8, margin: '0 0 8px' }}>
          Kite Login Successful
        </h1>
        <p style={{ textAlign: 'center', fontSize: 13, color: '#97b6a8', marginBottom: 24, lineHeight: 1.6 }}>
          Your request token has been saved. Redirecting to Settings in{' '}
          <strong style={{ color: '#54d18a' }}>{redirectCount ?? '…'}s</strong> — all fields will be autofilled.
        </p>

        {autoState !== 'idle' && (
          <div style={{
            marginBottom: 16, padding: '10px 12px', borderRadius: 8, fontSize: 12,
            background: autoState === 'success' ? 'rgba(24,137,79,0.12)' : autoState === 'failed' ? 'rgba(185,59,44,0.12)' : 'rgba(56,126,209,0.12)',
            color: autoState === 'success' ? '#54d18a' : autoState === 'failed' ? '#ef9f9f' : '#98c8f5',
            border: autoState === 'success' ? '1px solid rgba(24,137,79,0.25)' : autoState === 'failed' ? '1px solid rgba(185,59,44,0.25)' : '1px solid rgba(56,126,209,0.25)',
          }}>
            {autoState === 'connecting' ? 'Connecting automatically…' : autoMsg}
          </div>
        )}

        <div style={{ marginBottom: 20 }}>
          <div style={{ fontSize: 11, color: '#6b8f82', marginBottom: 6, ...mono }}>REQUEST TOKEN</div>
          <div style={{
            padding: '12px 14px', borderRadius: 10, background: '#0e1512',
            border: '1px solid rgba(24,137,79,0.3)', display: 'flex', gap: 10, alignItems: 'center',
          }}>
            <code style={{ flex: 1, fontSize: 13, color: '#54d18a', wordBreak: 'break-all', ...mono }}>{token}</code>
            <button
              onClick={copy}
              style={{
                padding: '6px 12px', borderRadius: 6, cursor: 'pointer', flexShrink: 0,
                background: copied ? 'rgba(24,137,79,0.3)' : 'rgba(24,137,79,0.15)',
                color: '#54d18a', border: '1px solid rgba(24,137,79,0.35)',
                fontWeight: 600, fontSize: 11, whiteSpace: 'nowrap',
              }}
            >
              {copied ? '✓ Copied' : 'Copy'}
            </button>
          </div>
          <div style={{ fontSize: 11, color: '#ef9f9f', marginTop: 6 }}>
            ⚠ This token expires in a few minutes. Paste it into Settings right away.
          </div>
        </div>

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
          <a href="/settings" style={{
            padding: '9px 22px', borderRadius: 8, background: '#18894f', color: '#fff',
            textDecoration: 'none', fontWeight: 700, fontSize: 13, display: 'inline-block',
          }}>
            Go to Settings now →
          </a>
        </div>
      </div>
    </div>
  );
}
