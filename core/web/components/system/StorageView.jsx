'use client';
// T-2507 (design 4): System › Storage and settings: the stores card, then Every setting (EverySetting.jsx, the one
// settings list with each rule's enforcement chip and the controls, the alerts-per-day cap included).
// T-1516 (owner 23 Oct 22:50): System › Storage. What each data store holds, how many days it keeps, its size and growth
// a day, its retention rule and the setting that sets it, the last copies (after-close, nightly snapshot, hourly safety,
// external drive) and the days of disk left at the current growth. Urgency first: the KPI strip (copies, the two disks,
// what is stored) and the one line under it say "Act now" for a failed or old copy or a disk running out, and the table
// lists the stores most urgent first (the service's order). One compact table; a store's details open in the drawer.
// Read-only: GET /api/ideas/operations/storage (useStorage), nothing here writes, places, modifies or cancels anything.
import {PageLayout, DataTable, useAgeNow, useDrawer} from '@/components/ui';
import {useSettingsOverview, useStorage} from '@/hooks/useSystem';
import {backupRows, diskRows, headline, storageKpis, storeRows} from './storage-model';
import EverySetting, {SettingsWords} from './EverySetting';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './StorageView.module.css';

function Pairs({rows, testId}) {
  return <dl className={styles.pairs} data-testid={testId}>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function StoreName({row}) {
  const drawer = useDrawer();
  return <button type="button" className={styles.name} data-store={row.id}
    onClick={() => drawer.open({id: `store:${row.id}`, title: row.name, state: <span className={styles.word} data-tone={row.tone}>{row.word}</span>,
      body: <Pairs rows={row.detail} testId="storage-store-detail" />})}>
    {row.level !== 'ok' ? <><span className={styles.word} data-tone={row.tone}>{row.word}</span>{' '}</> : null}
    <span className={styles.label}>{row.name}</span>
  </button>;
}

const COLUMNS = [
  {key: 'name', header: 'Store', render: row => <StoreName row={row} />},
  {key: 'held', header: 'Days held', render: row => <span title={row.range || undefined}>{row.held}</span>},
  {key: 'size', header: 'Size', align: 'end'},
  {key: 'growth', header: 'Growth a day', align: 'end'},
  {key: 'kept', header: 'Kept', render: row => <><span title={row.settingTitle}>{row.kept}</span>
    {row.backupNote ? <small className={styles.muted} data-testid="storage-backup-note" title={row.backupWhy} style={{display: 'block'}}>{row.backupNote}</small> : null}</>},
];

const EMPTY = 'No storage survey yet: the host measures the stores every 6 hours.';
const HOW = 'Read-only. Sizes are measured by this machine’s watchdog every 6 hours, outside market hours; copies and free space every minute.';
const LEVEL = {crit: 'act', act: 'watch', ok: 'info'};

/** T-2532: the stores' verdict (its word; the server's sentence and every problem in the drawer) and how it is measured. */
function storeGlance(head) {
  return [
    ...(head ? [{key: 'verdict', label: 'Every store', value: head.word, level: LEVEL[head.tone] || 'watch', title: 'Data stores',
      sentence: head.text, detail: <div data-tone={head.tone}><p className={styles.line}>{head.text}</p>
        {head.problems.map(p => <p key={p} className={styles.muted}>{p}</p>)}</div>}] : []),
    {key: 'how', label: 'Measured', value: 'Every 6 h', sentence: HOW},
  ];
}

function BackupList({rows}) {
  return <ul className={styles.list} data-testid="storage-backups">{rows.map(b => <li key={b.id} data-backup={b.id} data-tone={b.tone}>
    <p><b>{b.name}</b> <span className={styles.word} data-tone={b.tone}>{b.word}</span>{b.when ? <span className={styles.muted}> · {b.when}</span> : null}</p>
    <p className={styles.muted}>{b.why}</p>
    {b.detail ? <p className={styles.muted} title={b.detail}>{b.detail}</p> : null}
    <p className={styles.muted}>{b.what}</p>
  </li>)}</ul>;
}

function DiskList({rows}) {
  return <ul className={styles.list} data-testid="storage-disks">{rows.map(d => <li key={d.id} data-disk={d.id} data-tone={d.tone}>
    <p><b>{d.name}</b> <span className={styles.muted}>{d.free} free of {d.total} · grows {d.growth}</span></p>
    <p className={styles.muted}>{d.why}</p>
    <p className={styles.muted}>{d.basis}</p>
  </li>)}</ul>;
}

export default function StorageView() {
  const q = useStorage();
  const now = useAgeNow();
  const view = q.isError ? null : q.data || null;
  const kpis = storageKpis(view, {now, failed: q.isError, loading: q.isPending});
  if (view) {
    const backups = backupRows(view, now), disks = diskRows(view);
    for (const k of kpis) {
      if (k.id === 'backups') k.detail = <BackupList rows={backups} />;
      if (k.id === 'docker' || k.id === 'backupdrive') k.detail = <DiskList rows={disks} />;
    }
  }
  const head = headline(view);
  const rows = storeRows(view, now);
  const overview = useSettingsOverview();
  const cards = [
    {id: 'stores', title: 'Data stores', urgency: head?.tone === 'crit' ? 'act' : head?.tone === 'act' ? 'watch' : 'info',
      body: <div className={styles.body} data-testid="storage-stores">
        {q.isError ? <p role="alert" className={styles.line} data-tone="crit">The storage view did not answer.</p> : null}
        {q.isPending ? <p role="status" className="ui-state">Reading the storage survey…</p> : null}
        <GlanceRows scope="stores" label="Data stores: the checks" rows={storeGlance(head)} testId="storage-headline" />
        {view ? <DataTable label="Data stores" columns={COLUMNS} rows={rows} rowKey={r => r.id}
          empty={<p role="status" className="ui-state" title={EMPTY}>No storage survey yet</p>} /> : null}
      </div>},
    {id: 'settings', title: 'Every setting', urgency: 'info', body: <EverySetting />,
      detail: <SettingsWords rows={Array.isArray(overview.data?.settings) ? overview.data.settings : []} />},
  ];
  return <main className={styles.screen} data-page="system-storage" data-system-view="storage">
    <h1 className="ui-sr">System · Storage and settings</h1>
    <PageLayout label="System · Storage and settings" kpis={kpis} cards={cards} />
  </main>;
}
