'use client';

import { useEffect, useState } from 'react';
import { completeKiteWithSavedSecret, getKiteStatus } from '@/lib/api-client';

/**
 * Kite OAuth callback page.
 * Zerodha redirects here after login:
 *   http://localhost:3000/kite-callback?request_token=XXX&action=login&status=success
 *
 * This page completes the connection with the API key + secret Athena saved server-side
 * (T-083). If that fails it shows the request token so the user can paste it into Settings.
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
        // T-083: the API key + secret were saved server-side before the redirect; the browser
        // only forwards the one-time request token. Nothing sensitive is written to storage.
        let ok = false;
        let msg = '';
        try {
          const current = await getKiteStatus();
          if (current?.connected) {
            ok = true;
            msg = 'Kite is already connected.';
          }
        } catch {}

        if (!ok) {
          if (!cancelled) setAutoState('connecting');
          try {
            const result = await completeKiteWithSavedSecret(t.trim());
            ok = true;
            msg = `Connected as ${result.user_name || result.user_id || 'Kite user'}.`;
          } catch (err) {
            msg = err?.message || 'Automatic connection failed. Copy the request token and complete it in Settings.';
          }
        }

        if (!cancelled) {
          setAutoState(ok ? 'success' : 'failed');
          setAutoMsg(msg);
        }
        // Result message only (no key, secret or token) so an open Settings tab can show it.
        try { localStorage.setItem('kite_oauth_result', JSON.stringify({ ok, message: msg })); } catch {}
        if (!ok) return;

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
          {redirectCount != null
            ? <>Redirecting to Settings in{' '}<strong style={{ color: '#54d18a' }}>{redirectCount}s</strong>.</>
            : 'Completing the connection with the credentials saved in Athena…'}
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
