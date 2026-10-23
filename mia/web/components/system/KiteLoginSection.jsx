'use client';
// T-1068 (owner 19 Oct: "kite session has expired but not finding place where i can launch login"): the Kite connection
// card (save the key, Log in on Kite, checks, disconnect) lived on Settings; when Settings was folded into System (T-985)
// the card was left out, so the daily login could not be started. The overview shows its state, the login button and
// the cash line (T-1072: short); the full card (key, checks, disconnect) is the "Kite, rules and data" tab. The
// login-error notice (?kite_error=) and the Kite result notice show here. Kite's own return goes to /kite-callback,
// which completes the login and comes back here. Places, modifies or cancels no order.
import {useEffect, useMemo, useState} from 'react';
import {KITE_LOGIN_PATH} from '@/lib/api-client';
import {useKiteStatus, useRiskBudget} from '@/hooks/useSystem';
import styles from './SystemWorkspace.module.css';
import {frozenAt, kiteState, phaseFor} from '@/components/settings/model';
import {Tag} from '@/components/settings/parts';
import {cashLine as cashLineOf, readStamp} from './model';

export function loginNotice(search) {
  const code = new URLSearchParams(search || '').get('kite_error');
  if (code === 'no_saved_key') return 'Saved API key not found: save the key and secret (step 1), then open Kite login.';
  if (code) return 'Could not open Kite login. Check that the MarketMind server is running, then try again.';
  return '';
}

export default function KiteLoginSection({config, Section}) {
  const dev = config?.machine?.role === 'dev';
  // T-1227: the Kite status and the cash line through hooks/useSystem (shared with the checks and the Kite tab); the
  // header refresh re-reads both (QueryProvider). Never read on the dev PC: a login there logs the live machine out.
  const kite = useKiteStatus({enabled: !dev});
  const budget = useRiskBudget();
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let text = loginNotice(window.location.search);
    try {
      const raw = localStorage.getItem('kite_oauth_result');
      if (raw) { localStorage.removeItem('kite_oauth_result'); text = String(JSON.parse(raw)?.message || '') || text; }
    } catch { /* optional */ }
    setNotice(text);
  }, []);

  const readAt = readStamp(dev ? [budget] : [kite, budget]);
  const now = useMemo(() => Date.now(), [readAt]);   // eslint-disable-line react-hooks/exhaustive-deps -- the phase is taken at each read
  const phase = useMemo(() => phaseFor(config, now), [config, now]);
  const kiteError = kite.isError ? kite.error?.message || 'unavailable' : '';
  const state = kiteState({status: kite.data ?? null, statusError: kiteError, phase, machineRole: config?.machine?.role, now,
    frozenAt: frozenAt(budget.data ?? null)});
  const cashLine = cashLineOf(budget.data ?? null, budget.isError ? budget.error?.message || 'unavailable' : '');

  return <Section id="kite" title={<>Zerodha Kite login <Tag tone={state.tone}>{state.tag}</Tag></>}
    help="Save the Kite key, log in on Kite each morning, check the read-only permissions. MarketMind never places an order."
    freshness={readAt} open={state.attention || Boolean(notice)}>
    {notice ? <p role="status">{notice}</p> : null}
    {/* T-1072: the overview keeps it short (state, the login button, cash); key, checks and disconnect are one tab away */}
    <div className={styles.kiteCompact} data-kite-state={state.code}>
      <p title={state.line}>{state.line}</p>
      {/* while the Kite status is being read the login button's place is kept (hidden), so the lines below it do not move
          down when it arrives (t1394-system CLS) */}
      {state.step2 && kite.data?.hasApiKey ? <a className={styles.kiteLogin} href={KITE_LOGIN_PATH}>{state.login}</a>
        : state.step2 && !kite.data && !kite.isError ? <span className={styles.kiteLogin} aria-hidden="true" style={{visibility: 'hidden'}}>{state.login || 'Open Kite login'}</span> : null}
      {!state.step2 ? <p className={styles.kiteWarn}>Development PC: never log in here.</p> : null}
      <p className={styles.kiteCash}>Start-of-day cash: {cashLine}</p>
      <a href="/system?view=settings">{kite.data?.hasApiKey ? 'Key, permission checks and disconnect' : 'Save the API key and secret (step 1)'} →</a>
    </div>
  </Section>;
}
