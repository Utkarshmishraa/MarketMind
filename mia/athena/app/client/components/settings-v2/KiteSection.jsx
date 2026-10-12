'use client';
// T-397 Connection → Zerodha Kite, in three steps (trader review must-fixes 2, 3 and 4; should-fixes on the key hint,
// probe causes, disconnect wording and the new-key warning).
//   1 Save the API key and secret: the secret is a password field, cleared after saving and never echoed.
//   2 Open Kite login: Kite returns to the callback, which completes the connection. The request token is never shown,
//     kept in the address bar or pasted. The redirect URL is READ from this machine's configuration.
//   3 Run the read-only permission checks.
// PC only: KitePhoneCard is the only thing the phone ever gets (no field, no key hint, no user ID, no cash).
import {useState} from 'react';
import {KITE_LOGIN_PATH, disconnectKite, getKiteDiagnostics, saveKiteAppCredentials} from '@/lib/api-client';
import {copyPlainText} from '@/lib/clipboard';
import {KITE_DOC, PROBE_LABEL, keyHintText, probeCause} from './model';
import {Banner, LearnLine, Tag, Why} from './parts';
import {LEARN} from './teaching';
import styles from './SettingsV2.module.css';

export const KITE_TEXT = {
  newKeyWarning: 'Saving a new key and secret ends the current session.',
  disconnect: 'Ends the API session and keeps the key and secret; prices and fills stop until step 2.',
  disconnectConfirm: 'Disconnect Kite? This ends the API session and keeps the key and secret. Prices, quotes and fills stop until you log in again (step 2).',
  noToken: 'The request token is never shown, kept in the address bar or pasted (it lives only a few minutes).',
  lanRule: 'Through the legacy home Wi-Fi gateway the server refuses credential, login, account, holdings-import, margins and diagnostics requests; no form field is rendered there. Tailscale access is controlled by the private tailnet.',
};

export function RedirectUrl({redirect, onCopied}) {
  const url = redirect?.url || null;
  return (
    <div className={styles.field}>
      <span>Redirect URL (from this machine&apos;s configuration: {redirect?.source || 'not set'}); it must match your Kite app&apos;s redirect URL exactly</span>
      {url ? (
        <span className={styles.row}>
          <code className={styles.code}>{url}</code>
          <button type="button" className={styles.btn} onClick={async () => {
            try { await copyPlainText(url); onCopied?.('Redirect URL copied. Paste it into your Kite app settings if they differ.'); }
            catch (e) { onCopied?.(`Copy failed: ${e?.message || 'not available'}`); }
          }}>Copy</button>
        </span>
      ) : (
        <span className={styles.row}>
          <Tag tone="act">NOT CONFIGURED</Tag>
          <span className={styles.mu}>
            Set {redirect?.key || 'MIA_KITE_REDIRECT_URL'} on this PC (client environment or /etc/mia/mia.conf) to the redirect URL registered on
            your Kite app{redirect?.problem ? ` (${redirect.problem})` : ''}. A mismatch makes Kite refuse the login.
          </span>
        </span>
      )}
    </div>
  );
}

export function DiagnosticsTable({result, status}) {
  if (!result) return null;
  const checks = Array.isArray(result.checks) ? result.checks : [];
  if (!checks.length) return <p className={styles.note}>{result.message || 'No checks returned.'}</p>;
  return (
    <div className={styles.wrapx}>
      <table className={styles.tbl}>
        <thead><tr><th>Check</th><th>Result</th><th className={styles.n}>HTTP</th><th>Likely cause</th></tr></thead>
        <tbody>
          {checks.map(c => (
            <tr key={c.name}>
              <td>{PROBE_LABEL[c.name] || c.name}</td>
              <td><Tag tone={c.ok ? 'ok' : 'crit'}>{c.ok ? 'PASS' : 'FAIL'}</Tag></td>
              <td className={styles.n}>{c.httpStatus ?? '-'}</td>
              <td>{probeCause(c, status) || '-'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The PC's Kite section. `state` = kiteState(...); `status` = Athena's status body (or null). */
export function KiteConnection({state, status, redirect, cashLine, learn, onChanged, initialDiag = null}) {
  const [form, setForm] = useState({apiKey: '', apiSecret: ''});
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState('');
  const [diag, setDiag] = useState(initialDiag);
  const connected = Boolean(status?.connected);

  const save = async (event) => {
    event.preventDefault();
    if (!form.apiKey.trim() || !form.apiSecret.trim()) { setMsg('Enter both the API key and the API secret.'); return; }
    if (connected && !window.confirm(`${KITE_TEXT.newKeyWarning} Continue?`)) return;
    setBusy('save');
    try {
      const out = await saveKiteAppCredentials({api_key: form.apiKey.trim(), api_secret: form.apiSecret.trim()});
      setMsg(`Saved on this machine. Key ${keyHintText(out?.apiKeyHint)}; the secret is not shown again. Next: step 2.`);
      onChanged?.();
    } catch (e) {
      setMsg(e?.message || 'Saving failed.');
    } finally {
      setForm({apiKey: '', apiSecret: ''});   // never kept in the page, success or not
      setBusy('');
    }
  };
  const runChecks = async () => {
    setBusy('diag');
    try { setDiag(await getKiteDiagnostics()); } catch (e) { setDiag({checks: [], message: e?.message || 'Diagnostics unavailable'}); }
    finally { setBusy(''); }
  };
  const disconnect = async () => {
    if (!window.confirm(KITE_TEXT.disconnectConfirm)) return;
    setBusy('disc');
    try { await disconnectKite(); setMsg('Disconnected after your confirmation: key and secret kept; prices and fills stop until step 2.'); onChanged?.(); }
    catch (e) { setMsg(e?.message || 'Disconnect failed.'); }
    finally { setBusy(''); }
  };

  return (
    <section className={styles.card} aria-labelledby="kite-h">
      <h2 id="kite-h" className={styles.h2}>
        Zerodha Kite connection <Tag tone={state.tone}>{state.tag}</Tag>
        <Why>Kite gives one session per API key; the live machine owns it, and a login on the development PC logs it out.
          MarketMind reads only (a read-only tool allowlist; order tools are excluded). Static-IP registration under SEBI&apos;s
          retail-API framework concerns order APIs: not needed here (no order tools), UNVERIFIED against the circular.</Why>
      </h2>
      <LearnLine on={learn}>{LEARN.kite}</LearnLine>
      {state.banner ? <Banner tone={state.tone === 'crit' ? 'crit' : 'warn'} word={state.tag}>{state.banner}</Banner> : null}
      <dl className={styles.kv}>
        <div><dt>Session</dt><dd>{state.line}</dd></div>
        <div><dt>API key</dt><dd>{keyHintText(status?.apiKeyHint)}</dd></div>
        <div><dt>User</dt><dd>not reported by Athena&apos;s status (masked user ID UNAVAILABLE)</dd></div>
        <div><dt>Today&apos;s start-of-day cash</dt><dd>{cashLine}</dd></div>
      </dl>

      <ol className={styles.steps}>
        <li className={`${styles.stp} ${status?.hasApiKey ? styles.done : ''}`}>
          <span className={styles.n}>1</span>
          <form onSubmit={save} className={styles.stack} autoComplete="off">
            <h3 className={styles.h3t}>API key and secret {status?.hasApiKey ? <Tag tone="ok">SAVED</Tag> : null}</h3>
            <p className={styles.note}>From developers.kite.trade. Saved on this machine only; the secret is never shown again. {KITE_TEXT.newKeyWarning}</p>
            <div className={styles.fields}>
              <label className={styles.field}><span>API key</span>
                <input name="kite-api-key" value={form.apiKey} onChange={e => setForm(f => ({...f, apiKey: e.target.value}))} autoComplete="off" spellCheck={false} /></label>
              <label className={styles.field}><span>API secret</span>
                <input name="kite-api-secret" type="password" value={form.apiSecret} onChange={e => setForm(f => ({...f, apiSecret: e.target.value}))} autoComplete="new-password" /></label>
            </div>
            <RedirectUrl redirect={redirect} onCopied={setMsg} />
            <div><button type="submit" className={`${styles.btn} ${styles.pri}`} disabled={busy === 'save'}>{busy === 'save' ? 'Saving…' : 'Save key and secret'}</button></div>
          </form>
        </li>
        <li className={`${styles.stp} ${connected ? styles.done : ''}`}>
          <span className={styles.n}>2</span>
          <div className={styles.stack}>
            <h3 className={styles.h3t}>Log in on Kite</h3>
            {state.step2 ? (
              <>
                <p className={styles.note}>Opens the Kite login; Kite returns to this PC and the connection completes. {KITE_TEXT.noToken}</p>
                <div><a className={`${styles.btn} ${styles.pri}`} href={KITE_LOGIN_PATH} aria-disabled={!status?.hasApiKey}>{state.login}</a></div>
              </>
            ) : (
              <Banner tone="warn" word="DEVELOPMENT PC">Never log in here: step 2 is hidden. A login here logs the live machine out.</Banner>
            )}
          </div>
        </li>
        <li className={styles.stp}>
          <span className={styles.n}>3</span>
          <div className={styles.stack}>
            <h3 className={styles.h3t}>Check the permissions</h3>
            <p className={styles.note}>Profile, margins, quote, LTP and historical candles are probed read-only.</p>
            <div><button type="button" className={styles.btn} onClick={runChecks} disabled={busy === 'diag'}>{busy === 'diag' ? 'Checking…' : 'Run checks'}</button></div>
            <DiagnosticsTable result={diag} status={status} />
          </div>
        </li>
      </ol>
      <div className={styles.row}>
        <button type="button" className={`${styles.btn} ${styles.neg}`} onClick={disconnect} disabled={busy === 'disc' || !status?.hasAccessToken}>Disconnect</button>
        <span className={styles.note}>{KITE_TEXT.disconnect} Asks to confirm.</span>
      </div>
      <p className={styles.note}>{KITE_TEXT.lanRule}</p>
      <p className={styles.note}>Session expiry: {KITE_DOC.sessionEndIst} IST the next day (<a href={KITE_DOC.url} target="_blank" rel="noopener noreferrer">{KITE_DOC.source}</a>, read {KITE_DOC.read}).</p>
      {msg ? <p className={styles.msg} role="status">{msg}</p> : null}
    </section>
  );
}

/** The phone's only Kite view: the state word and line, nothing else (no key hint, user ID or cash). */
export function KitePhoneCard({state}) {
  const line = state.code === 'CONNECTED' ? state.line.replace(/ · login time not reported by Athena$/, '') : state.line;
  return (
    <section className={styles.card} aria-label="Zerodha Kite (read-only)">
      <h2 className={styles.h2}>Zerodha Kite <Tag tone={state.tone}>{state.tag}</Tag></h2>
      <p className={styles.note}>{line} · log in only on the live PC.</p>
      <p className={styles.note}>No user ID, cash or key hint over the Wi-Fi. Changes are made on the desk PC.</p>
    </section>
  );
}
