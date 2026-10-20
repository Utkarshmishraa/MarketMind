'use client';

import {useEffect, useMemo, useRef, useState} from 'react';
import {getBatchHealth, getKiteUsage, getSystemLinks} from '@/lib/api-client';
import {kiteUsageRows, kiteUsageSummary} from './kite-usage';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {banListHint} from '@/lib/batch-health';
import {istStamp} from '@/lib/ist-format';
import SessionV2 from '@/components/session-v2/SessionV2';
import ResearchOperations from '@/components/session-v2/ResearchOperations';
import BanListPanel from '@/components/BanListPanel';
import KiteLoginSection from './KiteLoginSection';
import {readableValue} from './setting-value';
import {SystemTabs} from './system-tabs';
import {anchoredTime, plainWords} from '@/components/settings-v2/model';
import styles from './SystemWorkspace.module.css';

const displayWords = value => plainWords(String(value ?? '')).text.replace(/\bAthena\b/gi, 'AI service');
const settingValue = row => {
  if (row?.secret) return {text: row.secret_set ? 'set' : 'not set', lines: null, title: ''};
  const anchored = anchoredTime(row);
  if (anchored.title) return {text: displayWords(`${anchored.text}${anchored.when ? ` ${anchored.when}` : ''}`), lines: null, title: anchored.title};
  // T-1069: the real value (an object or a list) is shown in plain words; the server's display string is a cut-off JSON
  // copy of it, used only for plain values
  const raw = row?.value !== null && typeof row?.value === 'object' ? row.value : (row?.display ?? row?.value);
  if (raw === null || raw === undefined || raw === '') return {text: 'Not recorded', lines: null, title: ''};
  if (typeof raw === 'object' && !Array.isArray(raw)) {
    const resolved = {};
    const titles = [];
    for (const [key, item] of Object.entries(raw)) {
      const time = anchoredTime(row, key);
      if (time.title) {
        resolved[key] = `${time.text}${time.when ? ` (${time.when})` : ''}`;
        titles.push(time.title);
      } else resolved[key] = item;
    }
    const {text, lines} = readableValue(resolved);
    return {text: displayWords(text), lines: lines && lines.map(([k, v]) => [displayWords(k), displayWords(v)]), title: titles.join('\n')};
  }
  return {text: displayWords(readableValue(raw).text), lines: null, title: ''};
};
const jobTone = status => (/^(SUCCESS|OK|PASS)/i.test(String(status || '')) ? 'ok' : /FAIL|ERROR/i.test(String(status || '')) ? 'critical' : 'action');
const safeSettingValue = row => settingValue(row).text;
const settingLabel = row => displayWords(String(row?.label || row?.name || row?.key || row?.id || 'Setting').replace(/[._-]+/g, ' '));

function SettingValue({row}) {
  const {text, lines, title} = settingValue(row);
  const hover = [title, row?.where ? `From ${row.where}` : ''].filter(Boolean).join('\n') || undefined;
  if (!lines) return <dd title={hover}>{text}</dd>;
  return <dd title={hover}><ul className={styles.valueLines}>{lines.map(([k, v]) => <li key={k}><span>{k}</span><b>{v}</b></li>)}</ul></dd>;
}

function Freshness({value}) {
  return <span className={styles.freshness} title={value ? `Read ${istStamp(value)}` : 'Read time not available'}>
    {value ? `Read ${istStamp(value)}` : 'Freshness unavailable'}
  </span>;
}

function Section({id, title, help, freshness, children, open = false}) {
  return <details className={styles.card} data-system-section={id} open={open}>
    <summary><h2 className={styles.summaryTitle}>{title}</h2><Freshness value={freshness} /><span className={styles.info} title={help} aria-label={help}>ⓘ</span></summary>
    <div className={styles.body}>{children}</div>
  </details>;
}

export default function SystemWorkspace({config, kiteConfig = null}) {
  const [links, setLinks] = useState(null);
  const [batch, setBatch] = useState(null);
  const [settings, setSettings] = useState(null);
  const [kiteUse, setKiteUse] = useState(null);
  const [errors, setErrors] = useState({});
  const [query, setQuery] = useState('');
  const searchRef = useRef(null);
  // T-1072: text typed before the page finished loading still filters (and opens) the settings groups
  useEffect(() => { const typed = searchRef.current?.value; if (typed) setQuery(typed); }, []);
  // T-1022: each section renders as soon as its own read settles (the nightly-jobs read took 19 s live and held the
  // services and settings back); 'none returned' is said only after that section's read settled
  const [done, setDone] = useState({links: false, batch: false, settings: false, kiteUse: false});

  useEffect(() => {
    let active = true;
    const read = (key, promise, setValue, failText) => promise.then(
      value => { if (active) { setValue(value); setErrors(e => ({...e, [key]: ''})); } },
      () => { if (active) { setValue(null); setErrors(e => ({...e, [key]: failText})); } },
    ).finally(() => { if (active) setDone(d => ({...d, [key]: true})); });
    read('links', getSystemLinks(), setLinks, 'Service status is unavailable.');
    read('batch', getBatchHealth(), setBatch, 'Nightly job status is unavailable.');
    read('settings', loadSettingsOverview(), setSettings, 'Settings overview is unavailable.');
    read('kiteUse', getKiteUsage(), setKiteUse, 'Operations summary unavailable');
    return () => { active = false; };
  }, []);

  const serviceItems = Array.isArray(links?.items) ? links.items : [];
  const settingsRows = Array.isArray(settings?.settings) ? settings.settings : [];
  const visibleSettings = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const rows = settingsRows.filter(row => [row.group, row.category, settingLabel(row), row.label, row.name, row.key, row.id, row.description, safeSettingValue(row)]
      .join(' ').toLowerCase().includes(needle));
    const grouped = new Map();
    for (const row of rows) {
      const group = row.group || row.category || 'Other settings';
      grouped.set(group, [...(grouped.get(group) || []), row]);
    }
    return [...grouped.entries()];
  }, [settingsRows, query]);

  const staleBacktest = (batch?.alerts || []).find(alert => alert.kind === 'BACKTEST_RESULTS_STALE');
  const missingBanList = Boolean(banListHint(batch));
  const healthStamp = batch?.observed_at || batch?.as_of || null;
  const jobsStamp = batch?.observed_at || links?.observed_at || links?.as_of || null;
  const settingsStamp = settings?.generated_at || settings?.observed_at || null;

  return <main className={styles.page} data-system-page>
    <header className={styles.header}>
      <div><h1>System</h1><p>Readiness, services, nightly jobs, and the settings they use.</p></div>
      <span className={styles.readOnly}>Read-only (except the Kite login)</span>
    </header>
    <SystemTabs view="overview" />

    <div className={styles.sections}>
      {/* T-1068: the Kite login (lost when Settings was folded in here) sits above the readiness checks in the first column */}
      <div className={styles.column}>
        <KiteLoginSection config={kiteConfig || config} Section={Section} />
        {/* owner 20 Oct ("f and ban update is at the bottom, change that"): a morning action like the Kite login, so it
            sits right under it, not after every service and nightly job */}
        <BanListPanel missing={missingBanList} onLoaded={() => getBatchHealth().then(setBatch).catch(() => {})} />
        <Section id="health" title="Health and readiness" help="Today's read-only service and readiness checks." freshness={healthStamp} open>
          <SessionV2 config={config} compact sharedBatchHealth={batch} sharedBatchError={errors.batch} />
        </Section>
      </div>

      <Section id="services" title="Services and nightly jobs" help="Service status and recorded background job results. No job is started here." freshness={jobsStamp} open>
        {/* T-1072: less text: research scans fold away; a service shows a dot, its name and time (the word only when not UP) */}
        <details className={styles.fold}><summary>Research scans</summary><ResearchOperations now={Date.now()} /></details>
        {errors.links ? <p role="alert">{errors.links}</p> : null}
        <ul className={styles.serviceList}>
          {serviceItems.map(item => <li key={item.name} data-status={String(item.status || 'UNKNOWN').toLowerCase()} title={[item.status, item.description ? displayWords(item.description) : ''].filter(Boolean).join(': ') || undefined}>
            <span className={styles.dot} aria-hidden="true" /><b>{displayWords(item.name)}</b><span>{['UP', 'DEGRADED'].includes(item.status) ? '' : displayWords(item.status === 'NOT_DEPLOYED' ? 'Not deployed' : item.status || 'Unknown')}</span>
            {item.ms != null ? <small>{item.ms} ms</small> : null}
          </li>)}
        </ul>
        {!errors.links && !serviceItems.length ? <p role="status">{done.links ? 'No service checks were returned.' : 'Checking services…'}</p> : null}
        {/* T-1143: three fixed rows from first paint (no shift); the full counts are in each row's tooltip */}
        {(() => { const sum = kiteUsageSummary(done.kiteUse ? kiteUse : null, errors.kiteUse); return <div className={styles.kiteUse} data-testid="kite-usage" data-status={kiteUse?.status || (errors.kiteUse ? 'UNAVAILABLE' : 'LOADING')}>
          <p data-tone={sum.tone}><b>Kite API use</b> · {sum.text}</p>
          <ul className={styles.jobList}>{kiteUsageRows(done.kiteUse ? kiteUse : null).map(r => <li key={r.id} title={r.title || undefined} data-family={r.id}>
            <b>{r.name}</b><span data-tone={r.tone}>{r.text}</span></li>)}</ul>
        </div>; })()}
        {errors.batch ? <p role="alert">{errors.batch}</p> : null}
        {staleBacktest ? <p className={styles.warning} role="status" title={staleBacktest.message || undefined}>
          {staleBacktest.summary || 'Backtest results are stale.'}
        </p> : null}
        {!done.batch ? <p role="status" className={styles.quiet}>Checking nightly jobs…</p> : null}
        <ul className={styles.jobList}>{(batch?.jobs || []).map(job => { const name = job.job || job.name || job.id; const ran = job.finished_at || job.last_run_at || job.started_at; return <li key={`${name}-${job.session || ''}`}>
          <b>{displayWords(String(name || 'Job').replace(/_/g, ' '))}</b><span data-tone={jobTone(job.status)}>{displayWords(job.status || 'Status unavailable')}</span>
          <small title={ran ? `Last run ${istStamp(ran)}` : undefined}>{ran ? `Last run ${istStamp(ran)}` : 'Last run not recorded'}</small>
        </li>; })}</ul>
      </Section>

      <Section id="settings" title="Settings" help="Grouped values from the read-only settings overview. Secret values are never shown." freshness={settingsStamp} open>
        {errors.settings ? <p role="alert">{errors.settings}</p> : null}
        <label className={styles.searchLabel} htmlFor="system-settings-search">Search settings</label>
        <input ref={searchRef} id="system-settings-search" type="search" aria-label="Search settings" onChange={event => setQuery(event.target.value)} placeholder="Name, group, or value" />
        {!done.settings && !settingsRows.length ? <p role="status">Loading settings…</p> : visibleSettings.length ? visibleSettings.map(([group, rows]) => <details className={styles.settingsGroup} key={group} aria-label={displayWords(group)} open={Boolean(query.trim())}>
          <summary><h3>{displayWords(group)}</h3><span>{rows.length}</span></summary><dl>{rows.map((row, index) => <div key={row.id || row.key || `${group}-${index}`}>
            <dt title={row.meaning ? displayWords(row.meaning) : undefined}>{settingLabel(row)}</dt><SettingValue row={row} />
          </div>)}</dl>
        </details>) : <p role="status">{settingsRows.length ? 'No settings match this search.' : 'No settings were returned.'}</p>}
      </Section>
    </div>
  </main>;
}
