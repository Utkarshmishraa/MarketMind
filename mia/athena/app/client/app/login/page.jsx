'use client';

import { useState } from 'react';
import { safeNextPath } from '@/lib/web-access.mjs';

// T-231: login screen for home Wi-Fi access (the PC itself never sees it). The passcode goes to
// /api/web-access/login once; the session is an HttpOnly cookie, nothing is kept in browser storage.
export default function LoginPage() {
  const [passcode, setPasscode] = useState('');
  const [state, setState] = useState({ busy: false, error: '' });

  async function submit(event) {
    event.preventDefault();
    setState({ busy: true, error: '' });
    try {
      const response = await fetch('/api/web-access/login', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ passcode }),
        cache: 'no-store',
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body?.detail || `Login failed (HTTP ${response.status})`);
      setPasscode('');
      window.location.replace(safeNextPath(new URLSearchParams(window.location.search).get('next')));
    } catch (error) {
      setState({ busy: false, error: error.message || 'Login failed' });
    }
  }

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={submit}>
        <h1>Market Inteli Assist</h1>
        <p>Home Wi-Fi access. Enter the passcode set on the PC with <strong>Enable Phone Access</strong>.</p>
        <label htmlFor="mia-passcode">Passcode</label>
        <input id="mia-passcode" type="password" autoComplete="current-password" autoFocus required
          value={passcode} onChange={(e) => setPasscode(e.target.value)} disabled={state.busy} />
        <button type="submit" disabled={state.busy || !passcode}>{state.busy ? 'Checking…' : 'Log in'}</button>
        {state.error ? <p className="login-error" role="alert">{state.error}</p> : null}
        <p><a href="/dashboard">Return to MarketMind</a></p>
        <p className="login-note">Read-only decision support. No orders are placed from MIA.</p>
      </form>
    </main>
  );
}
