'use client';
// System overview (T-1227: container only). hooks/useSystem (React Query, one key per endpoint) -> ./model (words,
// groups, stamps) -> the cards below. Each card renders as soon as its own read settles (T-1022: the nightly-jobs read
// took 19 s live and must never hold the services and settings back). Read-only except the Kite login.
import {useEffect, useMemo, useRef, useState} from 'react';
import {useBatchHealth, useKiteUsage, useSettingsOverview, useSystemLinks} from '@/hooks/useSystem';
import {kiteUsageRows, kiteUsageSummary} from './kite-usage';
import {freshness, overviewView, settingsGroups} from './model';
import Session from '@/components/session/Session';
import ResearchOperations from '@/components/session/ResearchOperations';
import BanListPanel from '@/components/BanListPanel';
import KiteLoginSection from './KiteLoginSection';
import DecisionDiagnostics from './DecisionDiagnostics';
import {SystemTabs} from './system-tabs';
import styles from './SystemWorkspace.module.css';

function SettingValue({row}) {
  if (!row.lines) return <dd title={row.hover}>{row.text}</dd>;
  return <dd title={row.hover}><ul className={styles.valueLines}>{row.lines.map(([k, v]) => <li key={k}><span>{k}</span><b>{v}</b></li>)}</ul></dd>;
}

function Freshness({value}) {
  const read = freshness(value);
  return <span className={styles.freshness} title={read.title}>{read.text}</span>;
}

// A collapsible System card (details/summary): the overview's cards fold, which the shared Section primitive does not.
function Section({id, title, help, freshness: stamp, children, open = false}) {
  return <details className={styles.card} data-system-section={id} open={open}>
    <summary><h2 className={styles.summaryTitle}>{title}</h2><Freshness value={stamp} /><span className={styles.info} title={help} aria-label={help}>ⓘ</span></summary>
    <div className={styles.body}>{children}</div>
  </details>;
}

const settled = query => query.status !== 'pending';

export default function SystemWorkspace({config, kiteConfig = null}) {
  const links = useSystemLinks();
  const batch = useBatchHealth();
  const settings = useSettingsOverview();
  const kiteUse = useKiteUsage();
  const [query, setQuery] = useState('');
  const searchRef = useRef(null);
  // T-1072: text typed before the page finished loading still filters (and opens) the settings groups
  useEffect(() => { const typed = searchRef.current?.value; if (typed) setQuery(typed); }, []);

  const errors = {
    links: links.isError ? 'Service status is unavailable.' : '',
    batch: batch.isError ? 'Nightly job status is unavailable.' : '',
    settings: settings.isError ? 'Settings overview is unavailable.' : '',
    kiteUse: kiteUse.isError ? 'Operations summary unavailable' : '',
  };
  const done = {links: settled(links), batch: settled(batch), settings: settled(settings), kiteUse: settled(kiteUse)};
  const view = overviewView({links: links.data, batch: batch.data, settings: settings.data});
  const visibleSettings = useMemo(() => settingsGroups(view.settingsRows, query), [view.settingsRows, query]);
  const usage = done.kiteUse && !kiteUse.isError ? kiteUse.data ?? null : null;
  const usageSummary = kiteUsageSummary(usage, errors.kiteUse);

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
        <BanListPanel missing={view.missingBanList} onLoaded={() => batch.refetch()} />
        <Section id="health" title="Health and readiness" help="Today's read-only service and readiness checks." freshness={view.stamps.health} open>
          <Session config={config} compact />
        </Section>
        <DecisionDiagnostics />
      </div>

      <Section id="services" title="Services and nightly jobs" help="Service status and recorded background job results. No job is started here." freshness={view.stamps.jobs} open>
        {/* T-1072: less text: research scans fold away; a service shows a dot, its name and time (the word only when not UP) */}
        <details className={styles.fold}><summary>Research scans</summary><ResearchOperations now={Date.now()} /></details>
        {errors.links ? <p role="alert">{errors.links}</p> : null}
        <ul className={styles.serviceList}>
          {view.services.map(item => <li key={item.key} data-status={item.status} title={item.title}>
            <span className={styles.dot} aria-hidden="true" /><b>{item.name}</b><span>{item.word}</span>
            {item.ms ? <small>{item.ms}</small> : null}
          </li>)}
        </ul>
        {!errors.links && !view.services.length ? <p role="status">{done.links ? 'No service checks were returned.' : 'Checking services…'}</p> : null}
        {/* T-1143: three fixed rows from first paint (no shift); the full counts are in each row's tooltip */}
        <div className={styles.kiteUse} data-testid="kite-usage" data-status={usage?.status || (errors.kiteUse ? 'UNAVAILABLE' : 'LOADING')}>
          <p data-tone={usageSummary.tone}><b>Kite API use</b> · {usageSummary.text}</p>
          <ul className={styles.jobList}>{kiteUsageRows(usage).map(r => <li key={r.id} title={r.title || undefined} data-family={r.id}>
            <b>{r.name}</b><span data-tone={r.tone}>{r.text}</span></li>)}</ul>
        </div>
        {errors.batch ? <p role="alert">{errors.batch}</p> : null}
        {view.staleBacktest ? <p className={styles.warning} role="status" title={view.staleBacktest.title}>
          {view.staleBacktest.text}
        </p> : null}
        {!done.batch ? <p role="status" className={styles.quiet}>Checking nightly jobs…</p> : null}
        <ul className={styles.jobList}>{view.jobs.map(job => <li key={job.key}>
          <b>{job.name}</b><span data-tone={job.tone}>{job.status}</span>
          <small title={job.ranTitle}>{job.ran}</small>
        </li>)}</ul>
      </Section>

      <Section id="settings" title="Settings" help="Grouped values from the read-only settings overview. Secret values are never shown." freshness={view.stamps.settings} open>
        {errors.settings ? <p role="alert">{errors.settings}</p> : null}
        <label className={styles.searchLabel} htmlFor="system-settings-search">Search settings</label>
        <input ref={searchRef} id="system-settings-search" type="search" aria-label="Search settings" onChange={event => setQuery(event.target.value)} placeholder="Name, group, or value" />
        {!done.settings && !view.settingsRows.length ? <p role="status">Loading settings…</p> : visibleSettings.length ? visibleSettings.map(({group, title, rows}) => <details className={styles.settingsGroup} key={group} aria-label={title} open={Boolean(query.trim())}>
          <summary><h3>{title}</h3><span>{rows.length}</span></summary><dl>{rows.map(row => <div key={row.key}>
            <dt title={row.meaning}>{row.label}</dt><SettingValue row={row} />
          </div>)}</dl>
        </details>) : <p role="status">{view.settingsRows.length ? 'No settings match this search.' : 'No settings were returned.'}</p>}
      </Section>
    </div>
  </main>;
}
