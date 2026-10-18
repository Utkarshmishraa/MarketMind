'use client';

import {useEffect, useMemo, useState} from 'react';
import {getBatchHealth, getSystemLinks} from '@/lib/api-client';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {banListHint} from '@/lib/batch-health';
import {istStamp} from '@/lib/ist-format';
import SessionV2 from '@/components/session-v2/SessionV2';
import ResearchOperations from '@/components/session-v2/ResearchOperations';
import BanListPanel from '@/components/BanListPanel';
import {anchoredTime, plainWords} from '@/components/settings-v2/model';
import styles from './SystemWorkspace.module.css';

const displayWords = value => plainWords(String(value ?? '')).text.replace(/\bAthena\b/gi, 'AI service');
const settingValue = row => {
  if (row?.secret) return {text: row.secret_set ? 'set' : 'not set', title: ''};
  const anchored = anchoredTime(row);
  if (anchored.title) return {text: displayWords(`${anchored.text}${anchored.when ? ` ${anchored.when}` : ''}`), title: anchored.title};
  const value = row?.display ?? row?.value;
  if (value === null || value === undefined || value === '') return {text: 'Not recorded', title: ''};
  if (row?.value && typeof row.value === 'object' && !Array.isArray(row.value)) {
    const resolved = {};
    const titles = [];
    for (const [key, item] of Object.entries(row.value)) {
      const time = anchoredTime(row, key);
      if (time.title) {
        resolved[key] = `${time.text}${time.when ? ` (${time.when})` : ''}`;
        titles.push(time.title);
      } else resolved[key] = item;
    }
    return {text: displayWords(JSON.stringify(resolved)), title: titles.join('\n')};
  }
  return {text: displayWords(typeof value === 'object' ? JSON.stringify(value) : value), title: ''};
};
const safeSettingValue = row => settingValue(row).text;
const settingLabel = row => displayWords(String(row?.label || row?.name || row?.key || row?.id || 'Setting').replace(/[._-]+/g, ' '));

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

export default function SystemWorkspace({config}) {
  const [links, setLinks] = useState(null);
  const [batch, setBatch] = useState(null);
  const [settings, setSettings] = useState(null);
  const [errors, setErrors] = useState({});
  const [query, setQuery] = useState('');
  // T-1022: each section renders as soon as its own read settles (the nightly-jobs read took 19 s live and held the
  // services and settings back); 'none returned' is said only after that section's read settled
  const [done, setDone] = useState({links: false, batch: false, settings: false});

  useEffect(() => {
    let active = true;
    const read = (key, promise, setValue, failText) => promise.then(
      value => { if (active) { setValue(value); setErrors(e => ({...e, [key]: ''})); } },
      () => { if (active) { setValue(null); setErrors(e => ({...e, [key]: failText})); } },
    ).finally(() => { if (active) setDone(d => ({...d, [key]: true})); });
    read('links', getSystemLinks(), setLinks, 'Service status is unavailable.');
    read('batch', getBatchHealth(), setBatch, 'Nightly job status is unavailable.');
    read('settings', loadSettingsOverview(), setSettings, 'Settings overview is unavailable.');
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
      <span className={styles.readOnly}>Read-only</span>
    </header>

    <div className={styles.sections}>
      <Section id="health" title="Health and readiness" help="Today's read-only service and readiness checks." freshness={healthStamp} open>
        <SessionV2 config={config} compact sharedBatchHealth={batch} sharedBatchError={errors.batch} />
      </Section>

      <Section id="services" title="Services and nightly jobs" help="Service status and recorded background job results. No job is started here." freshness={jobsStamp} open>
        <ResearchOperations now={Date.now()} />
        {errors.links ? <p role="alert">{errors.links}</p> : null}
        <ul className={styles.serviceList}>
          {serviceItems.map(item => <li key={item.name} data-status={String(item.status || 'UNKNOWN').toLowerCase()} title={item.description ? displayWords(item.description) : undefined}>
            <span className={styles.dot} aria-hidden="true" /><b>{displayWords(item.name)}</b><span>{displayWords(item.status === 'NOT_DEPLOYED' ? 'Not deployed' : item.status || 'Unknown')}</span>
            {item.ms != null ? <small>{item.ms} ms</small> : null}
          </li>)}
        </ul>
        {!errors.links && !serviceItems.length ? <p role="status">{done.links ? 'No service checks were returned.' : 'Checking services…'}</p> : null}
        {errors.batch ? <p role="alert">{errors.batch}</p> : null}
        {staleBacktest ? <p className={styles.warning} role="status" title={staleBacktest.message || undefined}>
          {staleBacktest.summary || 'Backtest results are stale.'}
        </p> : <p className={styles.quiet}>No stale backtest-results warning is active.</p>}
        {!done.batch ? <p role="status" className={styles.quiet}>Checking nightly jobs…</p> : null}
        <ul className={styles.jobList}>{(batch?.jobs || []).map(job => { const name = job.job || job.name || job.id; const ran = job.finished_at || job.last_run_at || job.started_at; return <li key={`${name}-${job.session || ''}`}>
          <b>{displayWords(String(name || 'Job').replace(/_/g, ' '))}</b><span>{displayWords(job.status || 'Status unavailable')}</span>
          <small>{ran ? `Last run ${istStamp(ran)}` : 'Last run not recorded'}</small>
        </li>; })}</ul>
        <BanListPanel missing={missingBanList} onLoaded={() => getBatchHealth().then(setBatch).catch(() => {})} />
      </Section>

      <Section id="settings" title="Settings" help="Grouped values from the read-only settings overview. Secret values are never shown." freshness={settingsStamp} open>
        {errors.settings ? <p role="alert">{errors.settings}</p> : null}
        <label className={styles.searchLabel} htmlFor="system-settings-search">Search settings</label>
        <input id="system-settings-search" type="search" aria-label="Search settings" value={query} onChange={event => setQuery(event.target.value)} placeholder="Name, group, or value" />
        {!done.settings && !settingsRows.length ? <p role="status">Loading settings…</p> : visibleSettings.length ? visibleSettings.map(([group, rows]) => <section className={styles.settingsGroup} key={group} aria-label={displayWords(group)}>
          <h3>{displayWords(group)}</h3><dl>{rows.map((row, index) => <div key={row.id || row.key || `${group}-${index}`}>
            <dt>{settingLabel(row)}</dt><dd title={settingValue(row).title || undefined}>{safeSettingValue(row)}</dd>
          </div>)}</dl>
        </section>) : <p role="status">{settingsRows.length ? 'No settings match this search.' : 'No settings were returned.'}</p>}
      </Section>
    </div>
  </main>;
}
