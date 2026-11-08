'use client';
// T-3241 (owner 8 Nov 2026: "a lot of data but not displayed so a user can understand it"): System › Storage and
// settings as cards in vertical columns, ranked by urgency. "Act now" lists every copy, disk and store that is not OK
// (the service's verdict and how it is measured as glance rows over it); then one card per kind of store (Market data,
// Decisions and trades, News and AI, Logs and running, Backups and disks: storage-model storeGroups), the cards that need
// action first. A store is one compact row: its name (opens its full detail in the drawer), size, and a few words for
// days held, how long it is kept and its growth a day; the service's long reasons are tooltips and drawer text. Every
// setting (EverySetting.jsx) is its own card, two columns wide.
// T-1516 / T-2507: the KPI strip (copies, the two disks, what is stored) stays as it was.
// Read-only: GET /api/ideas/operations/storage (useStorage), nothing here writes, places, modifies or cancels anything.
import {PageLayout, useAgeNow, useDrawer} from '@/components/ui';
import {useSettingsOverview, useStorage} from '@/hooks/useSystem';
import {SETTINGS_CARD_COLS, actNowItems, backupRows, diskRows, headline, storageKpis, storeGroups} from './storage-model';
import EverySetting, {SettingsWords} from './EverySetting';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './StorageView.module.css';

const list = v => (Array.isArray(v) ? v : []);

function Pairs({rows, testId}) {
  return <dl className={styles.pairs} data-testid={testId}>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

/** A name that opens its detail in the drawer; its word in front when it is not OK. */
function Opener({id, name, level, tone, word, title, body, data}) {
  const drawer = useDrawer();
  return <button type="button" className={styles.name} {...data} title={title || undefined}
    onClick={() => drawer.open({id, title: name, state: <span className={styles.word} data-tone={tone}>{word}</span>, body})}>
    {level !== 'ok' ? <><span className={styles.word} data-tone={tone}>{word}</span>{' '}</> : null}
    <span className={styles.label}>{name}</span>
  </button>;
}

const storeDrawer = row => <Pairs rows={row.detail} testId="storage-store-detail" />;

function StoreName({row}) {
  return <Opener id={`store:${row.id}`} name={row.name} level={row.level} tone={row.tone} word={row.word} title={row.why}
    body={storeDrawer(row)} data={{'data-store': row.id}} />;
}

function StoreList({rows}) {
  return <ul className={styles.stores} data-testid="storage-store-rows">{rows.map(r => <li key={r.id} data-store-row={r.id} data-tone={r.tone}>
    <div className={styles.storeHead}><StoreName row={r} /><span className={styles.size}>{r.size}</span></div>
    <p className={styles.facts}>{r.facts.map(f => <span key={f.key} data-fact={f.key} title={f.title}>{f.text}</span>)}
      {r.backupNote ? <span data-testid="storage-backup-note" data-tone="act" title={r.backupWhy}>{r.backupNote}</span> : null}</p>
  </li>)}</ul>;
}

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

/** The copies (after-close, nightly, hourly, external drive) and the two disks: a row each, the reasons in the tooltip. */
function BackupList({rows}) {
  return <ul className={styles.list} data-testid="storage-backups">{rows.map(b => <li key={b.id} data-backup={b.id} data-tone={b.tone}>
    <div className={styles.storeHead}><b title={b.what || undefined}>{b.name}</b> <span className={styles.word} data-tone={b.tone} title={b.why}>{b.word}</span></div>
    {b.when ? <p className={styles.muted} title={b.detail || b.why}>{b.when}</p> : null}
  </li>)}</ul>;
}

function DiskList({rows}) {
  return <ul className={styles.list} data-testid="storage-disks">{rows.map(d => <li key={d.id} data-disk={d.id} data-tone={d.tone}>
    <div className={styles.storeHead}><b title={d.why}>{d.name}</b><span className={styles.size}>{d.free} free</span></div>
    <p className={styles.facts}><span>of {d.total}</span><span title={d.basis}>grows {d.growth}</span></p>
  </li>)}</ul>;
}

/** The full words of the copies and disks (the Backups and disks card's drawer and the KPIs' drawers). */
function CopiesDetail({backups, disks}) {
  return <div className={styles.body}>
    <ul className={styles.list}>{backups.map(b => <li key={b.id}><p><b>{b.name}</b> <span className={styles.word} data-tone={b.tone}>{b.word}</span>
      {b.when ? <span className={styles.muted}> · {b.when}</span> : null}</p><p className={styles.muted}>{b.why}</p>
      {b.detail ? <p className={styles.muted}>{b.detail}</p> : null}<p className={styles.muted}>{b.what}</p></li>)}</ul>
    <ul className={styles.list}>{disks.map(d => <li key={d.id}><p><b>{d.name}</b> <span className={styles.muted}>{d.free} free of {d.total} · grows {d.growth}</span></p>
      <p className={styles.muted}>{d.why}</p><p className={styles.muted}>{d.basis}</p></li>)}</ul>
  </div>;
}

/** Act now: each item's name and word (the reason is its tooltip; the name opens the full words). */
function ActNowList({items}) {
  if (!items.length) return <p role="status" className={styles.line} data-tone="ok" data-testid="storage-act-none">Nothing needs action</p>;
  return <ul className={styles.list} data-testid="storage-act-now">{items.map(i => <li key={`${i.kind}:${i.id}`} data-act-item={`${i.kind}:${i.id}`} data-tone={i.tone}>
    <div className={styles.storeHead}>
      <Opener id={`${i.kind}:${i.id}`} name={i.name} level={i.level} tone={i.tone} word={i.word} title={i.why}
        body={i.row ? storeDrawer(i.row) : <div className={styles.body}><p className={styles.line}>{i.why}</p>{i.when ? <p className={styles.muted}>{i.when}</p> : null}</div>} />
    </div>
    {i.when ? <p className={styles.muted} title={i.why}>{i.when}</p> : null}
  </li>)}</ul>;
}

export default function StorageView() {
  const q = useStorage();
  const now = useAgeNow();
  const view = q.isError ? null : q.data || null;
  const kpis = storageKpis(view, {now, failed: q.isError, loading: q.isPending});
  const backups = view ? backupRows(view, now) : [], disks = view ? diskRows(view) : [];
  if (view) {
    for (const k of kpis) {
      if (k.id === 'backups' || k.id === 'docker' || k.id === 'backupdrive') k.detail = <CopiesDetail backups={k.id === 'backups' ? backups : []} disks={k.id === 'backups' ? [] : disks} />;
    }
  }
  const head = headline(view);
  const items = actNowItems(view, now);
  const groups = storeGroups(view, now);
  const overview = useSettingsOverview();
  const worst = items[0]?.level;
  const cards = [
    {id: 'act', title: 'Act now', urgency: worst === 'act' ? 'act' : worst ? 'watch' : 'info', calm: !items.length, count: items.length,
      help: 'The copies, disks and stores that need a look, the most urgent first. Hover a name for the reason; click it for the full words.',
      body: <div className={styles.body} data-testid="storage-stores">
        {q.isError ? <p role="alert" className={styles.line} data-tone="crit">The storage view did not answer.</p> : null}
        {q.isPending ? <p role="status" className="ui-state">Reading the storage survey…</p> : null}
        <GlanceRows scope="stores" label="Data stores: the checks" rows={storeGlance(head)} testId="storage-headline" />
        {view && !list(view.stores).length ? <p role="status" className="ui-state" title={EMPTY}>No storage survey yet</p> : null}
        {view ? <ActNowList items={items} /> : null}
      </div>},
    ...groups.map(g => ({id: `stores-${g.id}`, title: g.title, urgency: g.urgency, count: g.rows.length + (g.backups?.length || 0),
      chip: <span className={styles.size} data-group-size="">{g.size}</span>,
      ...(g.id === 'copies' ? {detail: <><CopiesDetail backups={g.backups} disks={g.disks} />{g.rows.length ? <StoreList rows={g.rows} /> : null}</>} : {}),
      body: <div className={styles.body} data-store-group={g.id}>
        {g.backups ? <BackupList rows={g.backups} /> : null}
        {g.disks ? <DiskList rows={g.disks} /> : null}
        {g.rows.length ? <StoreList rows={g.rows} /> : null}
      </div>})),
    {id: 'settings', title: 'Every setting', urgency: 'info', w: SETTINGS_CARD_COLS, body: <EverySetting />,
      detail: <SettingsWords rows={Array.isArray(overview.data?.settings) ? overview.data.settings : []} />},
  ];
  return <main className={styles.screen} data-page="system-storage" data-system-view="storage">
    <h1 className="ui-sr">System · Storage and settings</h1>
    <PageLayout label="System · Storage and settings" kpis={kpis} cards={cards} />
  </main>;
}
