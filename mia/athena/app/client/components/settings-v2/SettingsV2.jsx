'use client';
// T-397 Settings v2 (behind ?settings=v2). Four sections in a side list, one mounted at a time; read on open and on the
// header refresh, no polling. Kite status first; Settings opens on Kite when it needs attention, otherwise on Rules.
// Localhost and the private Tailscale Serve entry point use the same full owner settings UI.
// Decides nothing; never places, modifies or cancels an order; changes no setting.
import {useCallback, useEffect, useMemo, useState} from 'react';
import {completeKiteWithSavedSecret, getBrokerAccounts} from '@/lib/api-client';
import {athenaBaseUrl, orchestratorBaseUrl} from '@/lib/backend-transport';
import {buildRows as buildSourceRows, fetchDataSources} from '@/lib/data-sources';
import {useMiaRefresh} from '@/lib/mia-refresh';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {consumeRequestToken} from '../../app/kite-callback/consume';
import {KiteConnection} from './KiteSection';
import {DataSection, SystemSection} from './OtherSections';
import {AccountFactsPanel, RulesRegistry} from './RulesSection';
import {
  UNAVAILABLE, baseLine, frozenAt, healthRows, initialSection, keyRows, kiteState, phaseFor,
} from './model';
import {Glossary, Tag} from './parts';
import {TOUR, glossaryItems, readLearn, writeLearn} from './teaching';
import styles from './SettingsV2.module.css';
import {getJson} from '@/lib/get-json';

/** Every read path this page uses (all existing GET routes). */
export const READ_PATHS = Object.freeze({
  kite: '/broker/kite/status (MarketMind server)',
  diagnostics: '/broker/kite/diagnostics (MarketMind server, on click)',
  riskBudget: '/api/orchestrator/risk-budget',
  settings: '/api/orchestrator/settings-overview',
  sources: '/api/data-sources (Data section only)',
  accounts: '/broker/accounts (MarketMind server, System section only)',
});

// T-1080: the chosen section (this tab only; a view preference, nothing sensitive)
const SECTION_KEY = 'mm.settings.section';

export const SECTIONS = [
  ['Connection', 'kite', 'Zerodha Kite'],
  ['Rules', 'rules', 'Rules and limits'],
  ['Data', 'data', 'Market data and imports'],
  ['System', 'system', 'Status and broker accounts'],
];

const settle = async (fn) => { try { return {data: await fn(), error: ''}; } catch (e) { return {data: null, error: e?.message || 'unavailable'}; } };

export default function SettingsV2({config}) {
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
    // The request token never stays in the address bar, on this page either (local or tailnet).
    const {token} = consumeRequestToken(window);
    setLearn(readLearn());
    // T-1080 root cause (gate 20 Oct): the view is replaced as the System navigation finishes, and a section chosen just
    // before that was lost (back to Rules). The chosen section lives in the address, so a fresh view restores it.
    let kept = new URLSearchParams(window.location.search).get('section');
    try { kept = kept || window.sessionStorage.getItem(SECTION_KEY); } catch { /* storage blocked: address only */ }
    if (SECTIONS.some(([, id]) => id === kept)) setSection(kept);
    try {
      const raw = localStorage.getItem('kite_oauth_result');
      if (raw) { localStorage.removeItem('kite_oauth_result'); setNotice(String(JSON.parse(raw)?.message || '')); }
    } catch { /* optional */ }
    const loginError = new URLSearchParams(window.location.search).get('kite_error');
    if (loginError === 'no_saved_key') setNotice('Saved API key not found: save the key and secret (step 1), then open Kite login.');
    else if (loginError) setNotice('Could not open Kite login. Check that the MarketMind server is running, then try again.');
    if (token) {
      completeKiteWithSavedSecret(token)
        .then(() => setNotice('Kite connected. The request token was used once and discarded.'))
        .catch(e => setNotice(`${e?.message || 'Kite did not accept the login'}. Open Kite login again (step 2).`));
    }
  }, []);

  const dev = config?.machine?.role === 'dev';
  const load = useCallback(async () => {
    setNow(Date.now());
    const [k, o, b] = await Promise.all([
      dev ? Promise.resolve({data: null, error: ''}) : settle(() => getJson(`${athenaBaseUrl()}/broker/kite/status`, 10_000)),
      settle(() => loadSettingsOverview()),
      settle(() => getJson(`${orchestratorBaseUrl()}/api/orchestrator/risk-budget`, 10_000)),
    ]);
    setKite(k); setOverview(o); setBudget(b);
  }, [dev]);
  useEffect(() => { load(); }, [load]);
  useMiaRefresh(load);

  useEffect(() => {
    if (section === 'data' && !sources.data && !sources.error) settle(() => fetchDataSources()).then(setSources);
    if (section === 'system' && !accounts.data && !accounts.error) settle(() => getBrokerAccounts()).then(setAccounts);
  }, [section, sources, accounts]);

  return (
    <SettingsV2View config={config} now={now} learn={learn}
      onLearn={() => { setLearn(v => { writeLearn(!v); return !v; }); }}
      section={section} onSection={id => {
        setSection(id);
        try { window.sessionStorage.setItem(SECTION_KEY, id); } catch { /* storage blocked */ }
        try { const url = new URL(window.location.href); url.searchParams.set('section', id); window.history.replaceState(window.history.state, '', url); } catch { /* address bar optional */ }
      }} kite={kite} budget={budget} overview={overview} sources={sources}
      accounts={accounts} notice={notice} onChanged={load} />
  );
}

/** Pure view (unit-tested with fixtures). */
export function SettingsV2View({config, now = Date.now(), learn = false, onLearn, section = null, onSection,
  kite = {}, budget = {}, overview = {}, sources = {}, accounts = {}, notice = '', onChanged}) {
  const phase = useMemo(() => phaseFor(config, now), [config, now]);
  const state = kiteState({status: kite.data, statusError: kite.error, phase, machineRole: config?.machine?.role, now,
    frozenAt: frozenAt(budget.data)});
  const rows = useMemo(() => keyRows(overview.data?.settings || [], {times: phase?.times || null, eraId: phase?.era || null}),
    [overview.data, phase]);
  const current = section || initialSection(state);
  const [tour, setTour] = useState(false);
  const [machineDetails, setMachineDetails] = useState(false);
  const machine = config?.machine?.role;
  const cashLine = budget.data
    ? (budget.data.equity != null ? `${baseLine(budget.data)}${frozenAt(budget.data) ? ` · read ${frozenAt(budget.data)}` : ''}` : `${UNAVAILABLE}: ${budget.data.unavailable?.base || 'not read yet'}`)
    : `${UNAVAILABLE}${budget.error ? `: ${budget.error}` : ''}`;
  const health = sources.data ? healthRows(sources.data, buildSourceRows) : null;

  return (
    <div className={styles.root} data-viewer="owner">
      <header className={styles.strip}>
        <span className={styles.machineLabel}>
          <b data-testid="machine-label">{machine === 'live' ? 'Live machine' : machine === 'dev' ? 'Development PC: never log in here' : 'Machine role not set'}</b>
          <button type="button" className={styles.machineInfoButton} aria-label="Machine details" aria-expanded={machineDetails}
            aria-controls="settings-machine-details" onClick={() => setMachineDetails(value => !value)}>ⓘ</button>
          {machineDetails && <span id="settings-machine-details" role="note" className={styles.machineNote}>
            This machine role comes from the environment, not a browser setting{config?.machine?.source ? ` · source: ${config.machine.source}` : ''}.
          </span>}
        </span>
        <span className={styles.pill}>Kite: <Tag tone={state.tone}>{state.tag}</Tag></span>
        <span className={styles.grow} />
        <button type="button" className={styles.chip} aria-pressed={learn} onClick={onLearn}>Learn {learn ? 'ON' : 'OFF'}</button>
        <button type="button" className={styles.chip} aria-expanded={tour} onClick={() => setTour(v => !v)}>Tour</button>
        <a className={styles.chip} href="/system?view=accounts" title="Broker accounts, holdings import and the market-data source switch">Accounts and imports</a>
      </header>
      {tour ? (
        <ol className={styles.tour} aria-label="Tour for this page">
          {TOUR.map(([where, text]) => <li key={where}><b>{where}</b>: {text}</li>)}
          <li><button type="button" className={styles.btn} onClick={() => setTour(false)}>Skip</button></li>
        </ol>
      ) : null}
      {notice ? <p className={styles.msg} role="status">{notice}</p> : null}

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
          {current === 'kite' ? <KiteConnection state={state} status={kite.data} redirect={config?.kiteRedirect} cashLine={cashLine} learn={learn} onChanged={onChanged} /> : null}
          {current === 'rules' ? (
            <>
              <AccountFactsPanel budget={budget.data} budgetError={budget.error} learn={learn} />
              <RulesRegistry overview={overview.data} overviewError={overview.error} rows={rows} learn={learn} />
            </>
          ) : null}
          {current === 'data' ? <DataSection health={health} error={sources.error} learn={learn} /> : null}
          {current === 'system' ? <SystemSection config={config} overview={overview.data} accounts={accounts.data} accountsError={accounts.error} learn={learn} /> : null}
          <Glossary items={glossaryItems(overview.data?.settings)} />
        </main>
      </div>
      {/* the release rule itself lives once, in the glossary (releaseRule); the footer only points at it */}
      <footer className={styles.foot} data-testid="settings-foot">Secrets never leave this machine and are never displayed. Settings are changed through the validated route outside the change freeze, not here.</footer>
    </div>
  );
}
