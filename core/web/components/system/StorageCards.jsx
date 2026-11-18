'use client';
// The storage cards of System › Settings (T-3409: the Storage tab joined Setup), ranked by urgency, from one prepared read (GET
// /api/ideas/view/system/storage; the storage survey, built when the host writes it). "Stores to check" lists every copy, disk
// and store that is not OK; then one card per kind of store (Market data, Decisions and trades, News and AI, Logs and
// running, Backups and disks), the cards that need action first. A store is one compact row: its name (opens its full
// detail in the drawer), size, days held, how long it is kept and its growth a day.
// Read-only: nothing here writes, places, modifies or cancels anything.
import {markHeld, useAgeNow, useDrawer} from '@/components/ui';
import {useSystemView} from '@/hooks/useSystemView';
import {heldRead} from '@/lib/system-view-part';
import {actNowItems, backupRows, diskFileRows, diskRows, headline, storageKpis, storeGroups} from './storage-model';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './StorageCards.module.css';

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

/** the stores' verdict (its word; the server's sentence and every problem in the drawer) and how it is measured. */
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
    <p className={styles.facts}><span>of {d.total}</span><span title={d.basis}>grows {d.growth}</span>
      {d.left ? <span data-fact="left" title={d.basis}>{d.left}</span> : null}
      {d.giveBack ? <span data-fact="give-back" data-tone="act" title={d.why}>{d.giveBack}</span> : null}</p>
    {d.consumers.length ? <p className={styles.facts} data-testid="storage-drive-consumers">
      {d.consumers.map(c => <span key={c.name} data-consumer="">{c.name} {c.size}</span>)}</p> : null}
  </li>)}</ul>;
}

/** Docker's disk file against its data and the weekly compact: a row each, the service's reason in the tooltip. */
function DiskFileList({rows}) {
  return <ul className={styles.list} data-testid="storage-disk-files">{rows.map(f => <li key={f.id} data-disk-file={f.id} data-tone={f.tone}>
    <div className={styles.storeHead}><b title={f.why}>{f.name}</b><span className={styles.size}>{f.value}</span></div>
    <p className={styles.facts}>{f.facts.map(t => <span key={t}>{t}</span>)}</p>
  </li>)}</ul>;
}

/** The full words of the copies and disks (the Backups and disks card's drawer and the KPIs' drawers). */
function CopiesDetail({backups, disks, diskFiles = []}) {
  return <div className={styles.body}>
    <ul className={styles.list}>{backups.map(b => <li key={b.id}><p><b>{b.name}</b> <span className={styles.word} data-tone={b.tone}>{b.word}</span>
      {b.when ? <span className={styles.muted}> · {b.when}</span> : null}</p><p className={styles.muted}>{b.why}</p>
      {b.detail ? <p className={styles.muted}>{b.detail}</p> : null}<p className={styles.muted}>{b.what}</p></li>)}</ul>
    <ul className={styles.list}>{disks.map(d => <li key={d.id}><p><b>{d.name}</b> <span className={styles.muted}>{d.free} free of {d.total} · grows {d.growth}</span></p>
      <p className={styles.muted}>{d.why}</p><p className={styles.muted}>{d.basis}</p>
      {d.consumers.length ? <p className={styles.muted}>Fills it: {d.consumers.map(c => `${c.name} ${c.size}`).join(', ')}</p> : null}</li>)}</ul>
    {diskFiles.length ? <ul className={styles.list}>{diskFiles.map(f => <li key={f.id}><p><b>{f.name}</b> <span className={styles.word} data-tone={f.tone}>{f.word}</span>
      <span className={styles.muted}> · {f.value}</span></p><p className={styles.muted}>{f.why}</p></li>)}</ul> : null}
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

/** -> {kpis, cards}: the storage tiles and cards for System › Settings. */
export function useStorageCards() {
  const q = useSystemView('storage');
  const part = q.part('storage');
  const now = useAgeNow();
  const view = part.body || null;
  const failed = part.failed && !view;
  const kpis = storageKpis(view, {now, failed, loading: part.loading});
  const backups = view ? backupRows(view, now) : [], disks = view ? diskRows(view) : [], diskFiles = view ? diskFileRows(view) : [];
  if (view) {
    for (const k of kpis) {
      if (k.id === 'backups' || k.id === 'drive' || k.id === 'backupdrive') k.detail = <CopiesDetail backups={k.id === 'backups' ? backups : []} disks={k.id === 'backups' ? [] : disks}
        diskFiles={k.id === 'drive' ? diskFiles : []} />;
    }
  }
  const head = headline(view);
  const groups = storeGroups(view, now);
  const items = actNowItems(view, now, {withCopies: !groups.some(g => g.id === 'copies')});   // ST4: each problem listed once
  const worst = items[0]?.level;
  const cards = [
    {id: 'storage-act', title: 'Stores to check', urgency: worst === 'act' ? 'act' : worst ? 'watch' : 'info', calm: !items.length, count: items.length,
      help: 'The copies, disks and stores that need a look, the most urgent first. Hover a name for the reason; click it for the full words.',
      body: <div className={styles.body} data-testid="storage-stores">
        {part.failed ? <p role="alert" className={styles.line} data-tone="crit">The storage survey could not be read: {part.reason}</p> : null}
        {part.loading ? <p role="status" className="ui-state">Reading the storage survey…</p> : null}
        <GlanceRows scope="stores" label="Data stores: the checks" rows={storeGlance(head)} testId="storage-headline" />
        {view && !list(view.stores).length ? <p role="status" className="ui-state" title={EMPTY}>No storage survey yet</p> : null}
        {view ? <ActNowList items={items} /> : null}
      </div>},
    ...groups.map(g => ({id: `stores-${g.id}`, title: g.title, urgency: g.urgency, count: g.rows.length + (g.backups?.length || 0),
      chip: <span className={styles.size} data-group-size="">{g.size}</span>,
      ...(g.id === 'copies' ? {detail: <><CopiesDetail backups={g.backups} disks={g.disks} diskFiles={g.diskFiles} />{g.rows.length ? <StoreList rows={g.rows} /> : null}</>} : {}),
      body: <div className={styles.body} data-store-group={g.id}>
        {g.backups ? <BackupList rows={g.backups} /> : null}
        {g.disks ? <DiskList rows={g.disks} /> : null}
        {g.diskFiles?.length ? <DiskFileList rows={g.diskFiles} /> : null}
        {g.rows.length ? <StoreList rows={g.rows} /> : null}
      </div>})),
  ];
  const held = heldRead(q);   // T-3944: a failed refresh keeps the last good survey, marked with its time
  return {kpis, cards: cards.map(card => markHeld(card, held))};
}
