'use client';
// Connection → Zerodha Kite, in three steps (trader review must-fixes 2, 3 and 4; should-fixes on the key hint,
// probe causes, disconnect wording and the new-key warning).
//   1 Save the API key and secret: the secret is a password field, cleared after saving and never echoed.
//   2 Open Kite login: Kite returns to the callback, which completes the connection. The request token is never shown,
//     kept in the address bar or pasted. The redirect URL is READ from this machine's configuration.
//   3 Run the read-only permission checks.
import {useState} from 'react';
import {KITE_LOGIN_PATH, disconnectKite, getKiteDiagnostics, saveKiteAppCredentials} from '@/lib/api-client';
import {copyPlainText} from '@/lib/clipboard';
import {accountTitle} from '@/lib/account-choice';
import {PROBE_LABEL, keyHintText, probeCause} from './model';
import {KITE_TOKEN} from '@/lib/kite-state';
import {Banner, Tag, Why} from './parts';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './Settings.module.css';

export const KITE_TEXT = {
  newKeyWarning: 'Saving a new key and secret ends the current session.',
  disconnect: 'Ends the API session and keeps the key and secret; prices and fills stop until step 2.',
  disconnectConfirm: 'Disconnect Kite? Key and secret stay; prices and fills stop until you log in (step 2).',
  noToken: 'The request token is never shown, kept in the address bar or pasted (it lives only a few minutes).',
};

/** The redirect URL sentences (the Kite help drawer; the step shows the URL and Copy only). */
export const redirectText = redirect => [
  `Redirect URL on this PC: ${redirect?.url ? 'set' : 'not set'} · must match your Kite app exactly`,
  ...(redirect?.url ? [] : [`Set this PC’s redirect URL to your Kite app’s${redirect?.problem ? ` (${redirect.problem})` : ''} · a mismatch blocks login`]),
];

export function RedirectUrl({redirect, onCopied}) {
  const url = redirect?.url || null;
  return (
    <div className={styles.field}>
      <span title={redirectText(redirect)[0]}>Redirect URL</span>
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
          <span className={styles.mu} title={redirectText(redirect)[1]}>Not set on this PC</span>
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

/** The PC's Kite section (System › Kite and accounts). `state` = kiteTabView(...); `status` = the server's status body
 * (or null). no cash line here (cash and the money needed per lot are the Ideas Size card's, design 8.1). */
export function KiteConnection({state, status, redirect, onChanged, initialDiag = null}) {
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
    <section className={`${styles.root} ${styles.card}`} aria-labelledby="kite-h">
      <h2 id="kite-h" className={styles.h2}>
        Zerodha Kite connection <Tag tone={state.tone}>{state.tag}</Tag>
        <Why>One session per API key: the live PC owns it · read-only, no order tools · static IP: order APIs only (not checked)</Why>
      </h2>
      <GlanceRows scope="kite" label="Kite session" rows={kiteRows(state, status)} />

      <ol className={styles.steps}>
        <li className={`${styles.stp} ${status?.hasApiKey ? styles.done : ''}`}>
          <span className={styles.n}>1</span>
          <form onSubmit={save} className={styles.stack} autoComplete="off">
            <h3 className={styles.h3t}>API key and secret {status?.hasApiKey ? <Tag tone="ok">SAVED</Tag> : null}</h3>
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
                {/* Owner 6 Nov 2026 ("after login it ask me to login again"): when connected, step 2 says it is done;
                    the re-login link stays, quiet, for a Kite logout before the 06:00 expiry */}
                {connected ? <p className={styles.mu} data-testid="kite-step2-done">Done · valid until {state.validUntil}</p> : null}
                <div><a className={state.primary ? `${styles.btn} ${styles.pri}` : styles.btn} data-emphasis={state.primary ? 'primary' : 'secondary'} href={KITE_LOGIN_PATH} aria-disabled={!status?.hasApiKey}>{state.login}</a></div>
              </>
            ) : (
              <Banner tone="warn" word="DEVELOPMENT PC">Never log in here</Banner>
            )}
          </div>
        </li>
        <li className={styles.stp}>
          <span className={styles.n}>3</span>
          <div className={styles.stack}>
            <h3 className={styles.h3t}>Check the permissions</h3>
            <div><button type="button" className={styles.btn} onClick={runChecks} disabled={busy === 'diag'}>{busy === 'diag' ? 'Checking…' : 'Run checks'}</button></div>
            <DiagnosticsTable result={diag} status={status} />
          </div>
        </li>
      </ol>
      <div className={styles.row}>
        <button type="button" className={`${styles.btn} ${styles.neg}`} onClick={disconnect} disabled={busy === 'disc' || !status?.hasAccessToken}>Disconnect</button>
        <span className={styles.note} title={KITE_TEXT.disconnect}>Asks to confirm</span>
      </div>
      {msg ? <p className={styles.msg} role="status">{msg}</p> : null}
    </section>
  );
}

/** T-3313 (owner 12 Nov 2026): a further Kite account: its own app's key and secret, its own login (the id rides back
 *  to the callback) and its own disconnect; nothing here touches the first account's session. Shown only when it is
 *  registered. T-3391: its role (row.role) says whether it is the main book or tracked; market data and the stream run
 *  on whichever key is logged in, so its login also adds its own Kite request budget. */
export function FurtherKiteAccount({row, onChanged, dev = false}) {
  const [form, setForm] = useState({apiKey: '', apiSecret: ''});
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState('');
  const id = row?.account || '';
  const save = async (event) => {
    event.preventDefault();
    if (!form.apiKey.trim() || !form.apiSecret.trim()) { setMsg('Enter both the API key and the API secret.'); return; }
    setBusy('save');
    try {
      const out = await saveKiteAppCredentials({api_key: form.apiKey.trim(), api_secret: form.apiSecret.trim(), account: id});
      setMsg(`Saved on this machine for ${row.label}. Key ${keyHintText(out?.apiKeyHint)}; the secret is not shown again.`);
      onChanged?.();
    } catch (e) {
      setMsg(e?.message || 'Saving failed.');
    } finally {
      setForm({apiKey: '', apiSecret: ''});   // never kept in the page, success or not
      setBusy('');
    }
  };
  const disconnect = async () => {
    if (!window.confirm(`Disconnect ${row.label}? Its trades stop being read until it logs in again.`)) return;
    setBusy('disc');
    try { await disconnectKite(id); setMsg(`${row.label} disconnected.`); onChanged?.(); }
    catch (e) { setMsg(e?.message || 'Disconnect failed.'); }
    finally { setBusy(''); }
  };
  return (
    <div className={styles.stack} data-testid="kite-further-account" data-account={id}>
      <p className={styles.mu}>{accountTitle(row)}: {row.connected
        ? (row.role === 'book' ? 'logged in · its trades are the main book; market data can run on its key'
          : 'logged in · its trades and positions are tracked')
        : row.setUp === false ? 'not set up on this machine yet (deploy with it registered)' : 'not logged in today'}</p>
      <form onSubmit={save} className={styles.stack} autoComplete="off">
        <div className={styles.fields}>
          <label className={styles.field}><span>API key ({row.label})</span>
            <input name={`kite-api-key-${id}`} value={form.apiKey} onChange={e => setForm(f => ({...f, apiKey: e.target.value}))} autoComplete="off" spellCheck={false} /></label>
          <label className={styles.field}><span>API secret ({row.label})</span>
            <input name={`kite-api-secret-${id}`} type="password" value={form.apiSecret} onChange={e => setForm(f => ({...f, apiSecret: e.target.value}))} autoComplete="new-password" /></label>
        </div>
        <div><button type="submit" className={styles.btn} disabled={busy === 'save' || row.setUp === false}>{busy === 'save' ? 'Saving…' : 'Save key and secret'}</button></div>
      </form>
      {dev ? <Banner tone="warn" word="DEVELOPMENT PC">Never log in here</Banner>
        : <div><a className={row.connected ? styles.btn : `${styles.btn} ${styles.pri}`} data-testid="kite-further-login"
          href={`${KITE_LOGIN_PATH}?${new URLSearchParams({account: id})}`} aria-disabled={!row.hasApiKey}>Log in {row.label} on Kite</a></div>}
      <div className={styles.row}>
        <button type="button" className={`${styles.btn} ${styles.neg}`} onClick={disconnect} disabled={busy === 'disc' || !row.connected}>Disconnect {row.label}</button>
      </div>
      {msg ? <p className={styles.msg} role="status">{msg}</p> : null}
    </div>
  );
}

const LEVEL = {ok: 'info', info: 'info', act: 'watch', crit: 'act'};

/** the session facts as glance rows (session, API key, user, when a login ends); each opens its sentence. */
export function kiteRows(state, status) {
  const hint = String(status?.apiKeyHint || '').replace(/[…·.]+$/u, '');
  return [
    {key: 'session', label: 'Session', value: state.short || state.tag, level: LEVEL[state.tone] || 'watch', testId: 'kite-session',
      sentence: [state.line, state.banner].filter(Boolean).join(' ')},
    {key: 'key', label: 'API key', value: hint ? `${hint.slice(0, 4)}····` : 'None saved', sentence: `API key: ${keyHintText(status?.apiKeyHint)}.`},
    {key: 'user', label: 'User', value: 'Not reported', sentence: 'The user is not reported by the MarketMind server’s status (masked user ID not available).'},
    {key: 'ends', label: 'A login ends', value: `${KITE_TOKEN.expiresAt} next day`, title: 'When a Kite session ends',
      detail: <p className={styles.note}>Session expiry: {KITE_TOKEN.expiresAt} IST the next day (<a href={KITE_TOKEN.url} target="_blank" rel="noopener noreferrer">{KITE_TOKEN.source}</a>, read {KITE_TOKEN.read}).</p>},
  ];
}

/** the Kite card's drawer (its title): every sentence the steps no longer carry on their face. */
export function KiteHelp({redirect}) {
  return <div className={styles.stack} data-testid="kite-help">
    <p className={styles.note}>Step 1, API key and secret: from developers.kite.trade. Saved on this machine only; the secret is never shown again. {KITE_TEXT.newKeyWarning}</p>
    {redirectText(redirect).map(line => <p key={line} className={styles.note}>{line}</p>)}
    <p className={styles.note}>Step 2, log in on Kite: opens the Kite login; Kite returns to this PC and the connection completes. {KITE_TEXT.noToken}</p>
    <p className={styles.note}>On a development PC never log in: step 2 is hidden there. A login there logs the live machine out.</p>
    <p className={styles.note}>Step 3, read-only checks: profile, margins, quote, LTP, historical candles.</p>
    <p className={styles.note}>Disconnect: {KITE_TEXT.disconnect} Asks to confirm.</p>
  </div>;
}
