// T-397: the Kite callback's view, kept apart from page.jsx (a page may only export its default).
import { KITE_LOGIN_PATH } from '@/lib/api-client';

export const CALLBACK_TEXT = {
  failedTitle: 'Kite login did not complete',
  retry: 'Open Kite login again',
  noToken: 'This page completes a Kite login. Open it only through Kite, from Settings on the desk PC.',
  cancelled: 'The Kite login was cancelled or returned an error.',
  statusUnavailable: 'Kite status unavailable: the connection check did not answer, so whether Kite is connected is not known.',
};

/** T-3539: the failure message; an unreadable status says so and is never shown as "not connected". */
export function failedMessage(error, status) {
  const base = error || 'Kite did not accept the login.';
  return status?.unavailable ? `${base} ${CALLBACK_TEXT.statusUnavailable}` : base;
}

const box = { minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg, #0e1116)', padding: 16 };
const card = { maxWidth: 520, width: '100%', borderRadius: 12, border: '1px solid var(--line, #2b3340)', background: 'var(--s1, #151a21)', padding: 24, color: 'var(--tx, #cdd5df)', overflowWrap: 'anywhere' };
const btn = { display: 'inline-flex', alignItems: 'center', minHeight: 36, padding: '6px 14px', borderRadius: 6, textDecoration: 'none', fontWeight: 600, fontSize: 13 };

/** Pure view (unit-tested). It has no token prop: there is nothing it could render. */
export function CallbackView({ phase, message, redirectCount }) {
  const failed = phase === 'failed' || phase === 'none';
  const title = phase === 'reading' ? 'Processing the Kite login…'
    : phase === 'connecting' ? 'Completing the connection…'
      : phase === 'success' ? 'Kite connected'
        : phase === 'failed' ? CALLBACK_TEXT.failedTitle : 'No Kite login to complete';
  return (
    <main style={box}>
      <section style={card} aria-live="polite" data-phase={phase}>
        <h1 style={{ fontSize: 18, margin: '0 0 8px' }}>{title}</h1>
        {message ? <p style={{ fontSize: 13, lineHeight: 1.6, margin: '0 0 16px', color: failed ? 'var(--crit, #ff8a80)' : 'var(--mu, #a9b2bf)' }}>{message}</p> : null}
        {phase === 'success' && redirectCount != null ? (
          <p style={{ fontSize: 13, margin: '0 0 16px', color: 'var(--mu, #a9b2bf)' }}>Returning to Settings in {redirectCount}s.</p>
        ) : null}
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          {failed ? (
            <a href={KITE_LOGIN_PATH} style={{ ...btn, background: 'var(--pri, #1f4f7a)', color: '#fff' }}>{CALLBACK_TEXT.retry}</a>
          ) : null}
          <a href="/system" style={{ ...btn, border: '1px solid var(--line, #2b3340)', color: 'inherit' }}>Back to System</a>
        </div>
        {failed ? (
          <p style={{ fontSize: 12, margin: '12px 0 0', color: 'var(--dim, #8f99a8)' }}>
            Log in only on the live desk PC: Kite allows one session per API key, so a login elsewhere logs it out.
          </p>
        ) : null}
      </section>
    </main>
  );
}
