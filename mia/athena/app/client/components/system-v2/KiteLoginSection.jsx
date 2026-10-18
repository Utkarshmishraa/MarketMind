'use client';
// T-1068 (owner 19 Oct: "kite session has expired but not finding place where i can launch login"): the Kite connection
// card (save the key, Log in on Kite, checks, disconnect) lived on Settings; when Settings was folded into System (T-985)
// the card was left out, so the daily login could not be started. It is back here, the same component as before, with
// the two things Settings did around it: the login-error notice (?kite_error=) and the Kite result notice. Kite's own
// return goes to /kite-callback, which completes the login and comes back here. Places, modifies or cancels no order.
import {useCallback, useEffect, useMemo, useState} from 'react';
import {athenaBaseUrl, orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {useMiaRefresh} from '@/lib/mia-refresh';
import {KiteConnection} from '@/components/settings-v2/KiteSection';
import {UNAVAILABLE, baseLine, frozenAt, kiteState, phaseFor} from '@/components/settings-v2/model';
import {Tag} from '@/components/settings-v2/parts';

const settle = async fn => { try { return {data: await fn(), error: ''}; } catch (e) { return {data: null, error: e?.message || 'unavailable'}; } };

export function loginNotice(search) {
  const code = new URLSearchParams(search || '').get('kite_error');
  if (code === 'no_saved_key') return 'Saved API key not found: save the key and secret (step 1), then open Kite login.';
  if (code) return 'Could not open Kite login. Check that the MarketMind server is running, then try again.';
  return '';
}

export default function KiteLoginSection({config, Section}) {
  const dev = config?.machine?.role === 'dev';
  const [kite, setKite] = useState({data: null, error: ''});
  const [budget, setBudget] = useState({data: null, error: ''});
  const [notice, setNotice] = useState('');
  const [now, setNow] = useState(() => Date.now());
  const [readAt, setReadAt] = useState(null);

  useEffect(() => {
    let text = loginNotice(window.location.search);
    try {
      const raw = localStorage.getItem('kite_oauth_result');
      if (raw) { localStorage.removeItem('kite_oauth_result'); text = String(JSON.parse(raw)?.message || '') || text; }
    } catch { /* optional */ }
    setNotice(text);
  }, []);

  const load = useCallback(async () => {
    setNow(Date.now());
    const [k, b] = await Promise.all([
      dev ? Promise.resolve({data: null, error: ''}) : settle(() => getJson(`${athenaBaseUrl()}/broker/kite/status`, 10_000)),
      settle(() => getJson(`${orchestratorBaseUrl()}/api/orchestrator/risk-budget`, 10_000)),
    ]);
    setKite(k); setBudget(b); setReadAt(new Date().toISOString());
  }, [dev]);
  useEffect(() => { load(); }, [load]);
  useMiaRefresh(load);

  const phase = useMemo(() => phaseFor(config, now), [config, now]);
  const state = kiteState({status: kite.data, statusError: kite.error, phase, machineRole: config?.machine?.role, now,
    frozenAt: frozenAt(budget.data)});
  const cashLine = budget.data
    ? (budget.data.equity != null ? `${baseLine(budget.data)}${frozenAt(budget.data) ? ` · read ${frozenAt(budget.data)}` : ''}` : `${UNAVAILABLE}: ${budget.data.unavailable?.base || 'not read yet'}`)
    : `${UNAVAILABLE}${budget.error ? `: ${budget.error}` : ''}`;

  return <Section id="kite" title={<>Zerodha Kite login <Tag tone={state.tone}>{state.tag}</Tag></>}
    help="Save the Kite key, log in on Kite each morning, check the read-only permissions. MarketMind never places an order."
    freshness={readAt} open={state.attention || Boolean(notice)}>
    {notice ? <p role="status">{notice}</p> : null}
    <KiteConnection state={state} status={kite.data} redirect={config?.kiteRedirect} cashLine={cashLine} learn={false} onChanged={load} />
  </Section>;
}
