'use client';
// T-397 Settings v2 (behind ?settings=v2). Four sections in a side list, one mounted at a time; read on open and on the
// header refresh, no polling. Kite status first; Settings opens on Kite when it needs attention, otherwise on Rules.
// The phone (any request over the home Wi-Fi, or until this browser is known to be the PC itself) gets a read-only
// view with NO credential UI at all: no field, no key hint, no user ID, no cash. The server refuses those requests too.
// Decides nothing; never places, modifies or cancels an order; changes no setting.
import {useCallback, useEffect, useMemo, useState} from 'react';
import {completeKiteWithSavedSecret, getBrokerAccounts} from '@/lib/api-client';
import {athenaBaseUrl, isLoopbackHostname, orchestratorBaseUrl} from '@/lib/backend-transport';
import {buildRows as buildSourceRows, fetchDataSources} from '@/lib/data-sources';
import {useMiaRefresh} from '@/lib/mia-refresh';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {consumeRequestToken} from '../../app/kite-callback/consume';
import {KitePhoneCard, KiteConnection} from './KiteSection';
import {DataSection, SystemSection} from './OtherSections';
import {RiskChangePanel, RulesRegistry} from './RulesSection';
import {
  UNAVAILABLE, baseLine, frozenAt, healthRows, initialSection, keyRows, kiteState, phaseFor,
} from './model';
import {Glossary, Tag} from './parts';
import {GLOSSARY, TOUR, readLearn, writeLearn} from './teaching';
import styles from './SettingsV2.module.css';

/** Every read path this page uses (all existing GET routes). */
export const READ_PATHS = Object.freeze({
  kite: '/broker/kite/status (Athena)',
  diagnostics: '/broker/kite/diagnostics (Athena, PC only, on click)',
  riskBudget: '/api/orchestrator/risk-budget (PC only)',
  settings: '/api/orchestrator/settings-overview',
  sources: '/api/data-sources (Data section only)',
  accounts: '/broker/accounts (Athena, PC only, System section only)',
});

export const SECTIONS = [
  ['Connection', 'kite', 'Zerodha Kite'],
  ['Rules', 'rules', 'Rules and limits'],
  ['Data', 'data', 'Market data and imports'],
  ['System', 'system', 'Status and broker accounts'],
];

async function getJson(url, ms = 10000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const response = await fetch(url, {cache: 'no-store', signal: controller.signal});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body?.detail ? String(body.detail) : `HTTP ${response.status}`);
    return body;
  } catch (error) {
    throw new Error(error?.name === 'AbortError' ? 'timed out' : error?.message || 'unreachable');
  } finally { clearTimeout(timer); }
}

const settle = async (fn) => { try { return {data: await fn(), error: ''}; } catch (e) { return {data: null, error: e?.message || 'unavailable'}; } };

export default function SettingsV2({config}) {
  // null until known; null and 'phone' both render the read-only view (no credential UI).
  const [viewer, setViewer] = useState(null);
  const [learn, setLearn] = useState(false);
  const [section, setSection] = useState(null);
  const [kite, setKite] = useState({data: null, error: ''});
  const [budget, setBudget] = useState({data: null, error: ''});
  const [overview, setOverview] = useState({data: null, error: ''});
  const [sources, setSources] = useState({data: null, error: ''});
  const [accounts, setAccounts] = useState({data: null, error: ''});
  const [notice, setNotice] = useState('');
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    // The request token never stays in the address bar, on this page either (PC or phone).
    const {token} = consumeRequestToken(window);
    const pc = !config?.lan && isLoopbackHostname(window.location.hostname);
    setViewer(pc ? 'pc' : 'phone');
    setLearn(readLearn());
    if (pc) {
      try {
        const raw = localStorage.getItem('kite_oauth_result');
        if (raw) { localStorage.removeItem('kite_oauth_result'); setNotice(String(JSON.parse(raw)?.message || '')); }
      } catch { /* optional */ }
      const loginError = new URLSearchParams(window.location.search).get('kite_error');
      if (loginError === 'no_saved_key') setNotice('Saved API key not found: save the key and secret (step 1), then open Kite login.');
      else if (loginError) setNotice('Could not open Kite login. Check that Athena is running, then try again.');
      if (token) {
        completeKiteWithSavedSecret(token)
          .then(() => setNotice('Kite connected. The request token was used once and discarded.'))
          .catch(e => setNotice(`${e?.message || 'Kite did not accept the login'}. Open Kite login again (step 2).`));
      }
    }
  }, [config?.lan]);

  const dev = config?.machine?.role === 'dev';
  const load = useCallback(async () => {
    if (!viewer) return;
    const pc = viewer === 'pc';
    setNow(Date.now());
    const [k, o, b] = await Promise.all([
      dev ? Promise.resolve({data: null, error: ''}) : settle(() => getJson(`${athenaBaseUrl()}/broker/kite/status`)),
      settle(() => loadSettingsOverview()),
      pc ? settle(() => getJson(`${orchestratorBaseUrl()}/api/orchestrator/risk-budget`)) : Promise.resolve({data: null, error: ''}),
    ]);
    setKite(k); setOverview(o); setBudget(b);
  }, [viewer, dev]);
  useEffect(() => { load(); }, [load]);
  useMiaRefresh(load);

  useEffect(() => {
    if (section === 'data' && !sources.data && !sources.error) settle(() => fetchDataSources()).then(setSources);
    if (section === 'system' && viewer === 'pc' && !accounts.data && !accounts.error) settle(() => getBrokerAccounts()).then(setAccounts);
  }, [section, viewer, sources, accounts]);

  return (
    <SettingsV2View config={config} viewer={viewer} now={now} learn={learn}
      onLearn={() => { setLearn(v => { writeLearn(!v); return !v; }); }}
      section={section} onSection={setSection} kite={kite} budget={budget} overview={overview} sources={sources}
      accounts={accounts} notice={notice} onChanged={load} />
  );
}

/** Pure view (unit-tested with fixtures). */
export function SettingsV2View({config, viewer, now = Date.now(), learn = false, onLearn, section = null, onSection,
  kite = {}, budget = {}, overview = {}, sources = {}, accounts = {}, notice = '', onChanged}) {
  const phone = viewer !== 'pc';
  const phase = useMemo(() => phaseFor(config, now), [config, now]);
  const state = kiteState({status: kite.data, statusError: kite.error, phase, machineRole: config?.machine?.role, now,
    frozenAt: phone ? null : frozenAt(budget.data)});
  const rows = useMemo(() => keyRows(overview.data?.settings || [], {times: phase?.times || null, eraId: phase?.era || null}),
    [overview.data, phase]);
  const current = section || initialSection(state, phone);
  const [tour, setTour] = useState(false);
  const machine = config?.machine?.role;
  const cashLine = budget.data
    ? (budget.data.equity != null ? `${baseLine(budget.data)}${frozenAt(budget.data) ? ` · read ${frozenAt(budget.data)}` : ''}` : `${UNAVAILABLE}: ${budget.data.unavailable?.base || 'not read yet'}`)
    : `${UNAVAILABLE}${budget.error ? `: ${budget.error}` : ''}`;
  const health = sources.data ? healthRows(sources.data, buildSourceRows) : null;

  return (
    <div className={styles.root} data-viewer={phone ? 'phone' : 'pc'}>
      <header className={styles.strip}>
        <b>{machine === 'live' ? 'Live machine' : machine === 'dev' ? 'Development PC: never log in here' : 'Machine role not set'}</b>
        <span className={styles.pill}>from the environment ({config?.machine?.source || 'unreadable'}), not a browser setting</span>
        <span className={styles.pill}>Kite: <Tag tone={state.tone}>{state.tag}</Tag></span>
        {phone ? <span className={`${styles.pill} ${styles.ro}`}>Read-only (home Wi-Fi)</span> : null}
        <span className={styles.grow} />
        <button type="button" className={styles.chip} aria-pressed={learn} onClick={onLearn}>Learn {learn ? 'ON' : 'OFF'}</button>
        <button type="button" className={styles.chip} aria-expanded={tour} onClick={() => setTour(v => !v)}>Tour</button>
        <a className={styles.chip} href="?settings=v1" title="Back to the current Settings page (remembered in this browser)">Current Settings</a>
      </header>
      {tour ? (
        <ol className={styles.tour} aria-label="Tour for this page">
          {TOUR.map(([where, text]) => <li key={where}><b>{where}</b>: {text}</li>)}
          <li><button type="button" className={styles.btn} onClick={() => setTour(false)}>Skip</button></li>
        </ol>
      ) : null}
      {notice && !phone ? <p className={styles.msg} role="status">{notice}</p> : null}

      {phone ? (
        // Phone: the connection state and the registry, read-only. No side list, no form, no key hint, no cash.
        <main className={styles.stack}>
          <KitePhoneCard state={state} />
          <RulesRegistry overview={overview.data} overviewError={overview.error} rows={rows} learn={learn} phone />
        </main>
      ) : (
      <div className={styles.split}>
        <nav className={styles.snav} aria-label="Settings sections">
          {SECTIONS.map(([group, id, label]) => (
            <div key={id}>
              <div className={styles.lbl}>{group}</div>
              <button type="button" aria-current={current === id} onClick={() => onSection?.(id)}>
                <span>{label}</span>
                {id === 'kite' ? <Tag tone={state.tone}>{state.tag}</Tag> : id === 'rules' ? <Tag>{String(rows.length)}</Tag> : null}
              </button>
            </div>
          ))}
        </nav>
        <main className={styles.stack}>
          {current === 'kite' ? (phone ? <KitePhoneCard state={state} />
            : <KiteConnection state={state} status={kite.data} redirect={config?.kiteRedirect} cashLine={cashLine} learn={learn} onChanged={onChanged} />) : null}
          {current === 'rules' ? (
            <>
              {!phone ? <RiskChangePanel budget={budget.data} budgetError={budget.error} learn={learn} /> : null}
              <RulesRegistry overview={overview.data} overviewError={overview.error} rows={rows} learn={learn} phone={phone} />
            </>
          ) : null}
          {current === 'data' ? <DataSection health={health} error={sources.error} learn={learn} phone={phone} /> : null}
          {current === 'system' ? <SystemSection config={config} overview={overview.data} accounts={accounts.data} accountsError={accounts.error} learn={learn} phone={phone} /> : null}
          <Glossary items={GLOSSARY} />
        </main>
      </div>
      )}
      <footer className={styles.foot}>Secrets never leave this machine and are never displayed. Settings are changed through the validated route in the 15:45-20:00 window, not here.</footer>
    </div>
  );
}
