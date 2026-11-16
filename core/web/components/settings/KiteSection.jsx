'use client';
// Owner 16 Nov 2026: every Kite account (A, B, any further one) is one card body, KiteConnection, with the same layout,
// fields, buttons and states. Connection → Zerodha Kite, in three steps (trader review must-fixes 2, 3 and 4; should-fixes on the key hint,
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
import {Banner, Tag} from './parts';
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

/** The account line under the card title: whose key it is, logged in or not, and what its trades are used for. */
export function accountLine(row, connected) {
  const name = row ? accountTitle(row) : 'Main Kite account';
  const login = connected ? 'logged in' : row?.setUp === false ? 'not set up on this machine yet (deploy with it registered)' : 'not logged in';
  const role = !row ? '' : row.role === 'book' ? ' · its trades are the main book; market data can run on its key' : ' · its trades and positions are tracked';
  return `${name}: ${login}${role}`;
}

/** Owner 16 Nov 2026: a further account's row (GET /api/broker/kite/accounts) as the item the Kite tab view reads, so
 *  every account card says its state in the same words (connected, no key, not verified, expired; never on a dev PC). */
export function accountItem(row, dev = false) {
  if (dev) return {state: 'dev'};
  if (row?.connected) return {state: 'connected'};
  if (row?.hasApiKey === false) return {state: 'unconfigured'};
  return {state: row?.tokenUnverified ? 'unverified' : 'expired'};
}

/** A further account's row as the status the card reads (the same fields as the broker's Kite status). */
export const accountStatus = row => ({connected: Boolean(row?.connected), hasApiKey: Boolean(row?.hasApiKey), hasAccessToken: Boolean(row?.connected),
  tokenExpired: Boolean(row?.tokenExpired), connectedSince: row?.connectedSince || null, apiKeyHint: row?.apiKeyHint || null});

/**
 * Owner 16 Nov 2026: the ONE Kite account card body (System › Kite and accounts): every account (A, B, any further one)
 * has the same layout, fields, buttons and states: its account line, the session rows, the three steps (key and
 * secret, log in on Kite, permission checks), Disconnect and its message. `account` is the account's row (null: the
 * main key before the accounts list is read); `state` = kiteTabView(...); `status` = the account's Kite status. A further
 * account's save, login and disconnect name it (its own key and session); nothing here touches another account.
 * The permission checks read the main key only (the broker's diagnostics route), so a further account's button says so.
 */
export function KiteConnection({state, status, redirect, onChanged, account = null, initialDiag = null}) {
  const [form, setForm] = useState({apiKey: '', apiSecret: ''});
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState('');
  const [diag, setDiag] = useState(initialDiag);
  const connected = Boolean(status?.connected);
  const id = account && !account.primary ? String(account.account || '') : '';
  const label = account?.label || 'Kite';
  const scope = id || 'primary';
  const setUp = account?.setUp !== false;

  const save = async (event) => {
    event.preventDefault();
    if (!form.apiKey.trim() || !form.apiSecret.trim()) { setMsg('Enter both the API key and the API secret.'); return; }
    if (connected && !window.confirm(`${KITE_TEXT.newKeyWarning} Continue?`)) return;
    setBusy('save');
    try {
      const out = await saveKiteAppCredentials({api_key: form.apiKey.trim(), api_secret: form.apiSecret.trim(), ...(id ? {account: id} : {})});
      setMsg(`Saved on this machine for ${label}. Key ${keyHintText(out?.apiKeyHint)}; the secret is not shown again. Next: step 2.`);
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
    if (!window.confirm(`Disconnect ${label}? ${KITE_TEXT.disconnectConfirm.replace(/^Disconnect Kite\? /, '')}`)) return;
    setBusy('disc');
    try { await disconnectKite(id); setMsg(`${label} disconnected after your confirmation: key and secret kept; prices and fills stop until step 2.`); onChanged?.(); }
    catch (e) { setMsg(e?.message || 'Disconnect failed.'); }
    finally { setBusy(''); }
  };
  const loginHref = id ? `${KITE_LOGIN_PATH}?${new URLSearchParams({account: id})}` : KITE_LOGIN_PATH;

  return (
    <section className={styles.root} data-testid="kite-account" data-account={scope} aria-label={`Kite login: ${label}`}>
      <p className={styles.mu} data-account-line="">{accountLine(account, connected)}</p>
      <GlanceRows scope={`kite-${scope}`} label={`Kite session: ${label}`} rows={kiteRows(state, status)} />
      {/* UI refinement K3 (review of 16 Nov 2026: the three setup steps stayed open when logged in, 735 / 786 px bodies):
          logged in, the face is the session; the steps fold (open again for a new key or a re-login) */}
      <details className={styles.setup} open={!connected} data-testid="kite-setup" data-connected={connected ? 'true' : undefined}>
      <summary className={styles.mu}>{connected ? 'Set up again: key, login, permission checks' : 'Set up: three steps'}</summary>
      <ol className={styles.steps}>
        <li className={`${styles.stp} ${status?.hasApiKey ? styles.done : ''}`} data-step="key">
          <span className={styles.n}>1</span>
          <form onSubmit={save} className={styles.stack} autoComplete="off">
            <h3 className={styles.h3t}>API key and secret {status?.hasApiKey ? <Tag tone="ok">Saved</Tag> : null}</h3>
            <div className={styles.fields}>
              <label className={styles.field}><span>API key</span>
                <input name={`kite-api-key-${scope}`} value={form.apiKey} onChange={e => setForm(f => ({...f, apiKey: e.target.value}))} autoComplete="off" spellCheck={false} /></label>
              <label className={styles.field}><span>API secret</span>
                <input name={`kite-api-secret-${scope}`} type="password" value={form.apiSecret} onChange={e => setForm(f => ({...f, apiSecret: e.target.value}))} autoComplete="new-password" /></label>
            </div>
            <RedirectUrl redirect={redirect} onCopied={setMsg} />
            <div><button type="submit" className={`${styles.btn} ${styles.pri}`} disabled={busy === 'save' || !setUp}>{busy === 'save' ? 'Saving…' : 'Save key and secret'}</button></div>
          </form>
        </li>
        <li className={`${styles.stp} ${connected ? styles.done : ''}`} data-step="login">
          <span className={styles.n}>2</span>
          <div className={styles.stack}>
            <h3 className={styles.h3t}>Log in on Kite</h3>
            {state.step2 ? (
              <>
                {/* Owner 6 Nov 2026 ("after login it ask me to login again"): when connected, step 2 says it is done;
                    the re-login link stays, quiet, for a Kite logout before the 06:00 expiry */}
                {connected ? <p className={styles.mu} data-testid="kite-step2-done">Done · valid until {state.validUntil}</p> : null}
                <div><a className={state.primary ? `${styles.btn} ${styles.pri}` : styles.btn} data-emphasis={state.primary ? 'primary' : 'secondary'}
                  href={loginHref} data-testid="kite-login" aria-disabled={!status?.hasApiKey}>{state.login}</a></div>
              </>
            ) : (
              <Banner tone="warn" word="DEVELOPMENT PC">Never log in here</Banner>
            )}
          </div>
        </li>
        <li className={styles.stp} data-step="checks">
          <span className={styles.n}>3</span>
          <div className={styles.stack}>
            <h3 className={styles.h3t}>Check the permissions</h3>
            <div><button type="button" className={styles.btn} onClick={runChecks} disabled={busy === 'diag' || Boolean(id)}>{busy === 'diag' ? 'Checking…' : 'Run checks'}</button></div>
            {id ? <p className={styles.note}>The read-only checks run on the main account’s key only for now.</p> : <DiagnosticsTable result={diag} status={status} />}
          </div>
        </li>
      </ol>
      </details>
      <div className={styles.row}>
        <button type="button" className={`${styles.btn} ${styles.neg}`} onClick={disconnect} disabled={busy === 'disc' || !status?.hasAccessToken}>Disconnect</button>
        <span className={styles.note} title={KITE_TEXT.disconnect}>Asks to confirm</span>
      </div>
      {msg ? <p className={styles.msg} role="status">{msg}</p> : null}
    </section>
  );
}

const LEVEL = {ok: 'info', info: 'info', act: 'watch', crit: 'act'};

/** the session facts as glance rows (session, API key, when a login ends); each opens its sentence.
 *  UI refinement K2 (review of 16 Nov 2026: "API key: None saved" beside step 1 "API key and secret SAVED"): ONE source
 *  for "key saved", the account's status.hasApiKey; the masked hint only adds the first letters when it is known.
 *  K5: the user row is gone while the server does not report a user (an unknown row says nothing). */
export function kiteRows(state, status) {
  const hint = String(status?.apiKeyHint || '').replace(/[…·.]+$/u, '');
  const saved = Boolean(status?.hasApiKey) || Boolean(hint);
  return [
    {key: 'session', label: 'Session', value: state.short || state.tag, level: LEVEL[state.tone] || 'watch', testId: 'kite-session',
      sentence: [state.line, state.banner].filter(Boolean).join(' ')},
    {key: 'key', label: 'API key', value: hint ? `${hint.slice(0, 4)}····` : saved ? 'Saved' : 'None saved',
      sentence: saved && !hint ? 'API key: saved on this machine (its first letters are not reported).' : `API key: ${keyHintText(status?.apiKeyHint)}.`},
    ...(status?.userId ? [{key: 'user', label: 'User', value: String(status.userId), sentence: `Kite user ${status.userId}.`}] : []),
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
    <p className={styles.note}>One session per API key: the live PC owns it · read-only, no order tools.</p>
    <p className={styles.note}>Each account has its own key, secret, login and disconnect.</p>
    <p className={styles.note}>The read-only checks run on the main account’s key only.</p>
  </div>;
}
