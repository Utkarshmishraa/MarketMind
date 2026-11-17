// (owner 23 Oct 22:50: "we are not getting any details on how data storage is working, how many days of data is
// being stored, all those details are missing on System"): System › Storage, the pure view model of
// GET /api/ideas/operations/storage (core/orchestrator/storage_view.py). The service decides every state (act now / check / ok),
// the order (most urgent first), the growth and the headroom; this file only formats them in words (lib/plain-words); the
// measured time goes to the KPI strip as asOf, so the one age rule applies. Unit-tested in
// tests/t1516-storage-model.test.js; its cards are StorageCards.jsx (System › Settings).
import {plain, plainText} from '@/lib/plain-words';
import {sizeText} from '@/lib/ui-core/size.js';
import {istClock, istDate} from '@/lib/ist-format';   // the one IST format

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
/** service level -> the template's tone: act now is red, check amber, ok green */
export const TONE = Object.freeze({act: 'crit', check: 'act', ok: 'ok'});
export const LEVEL_WORD = Object.freeze({act: 'Act now', check: 'Check', ok: 'OK'});
/** the sizes are measured every 6 h by the host; past the service's own 26 h limit they are stale */
export const MEASURED_STALE_AFTER_S = 26 * 3600;
// the data volumes in words (deploy/docker/data-volumes.json keys; the key itself stays in the tooltip)
export const VOLUME_WORDS = Object.freeze({
  'orchestrator-state': 'decisions data', 'tracker-state': 'trades data', 'insight-data-state': 'market data',
  'replay-data': 'replay and candle data', 'server-state': 'server data', 'server-candles': 'chart candle cache',
  'aiad-state': 'AI service data', 'kite-limiter': 'Kite rate limiter', 'client-cache': 'web app cache',
});

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "2026-10-15" -> "15 Oct" (same year as `year`) or "15 Oct 2025" */
export function dayText(day, year) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(day || ''));
  if (!m) return '';
  const text = `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}`;
  return Number(m[1]) === year ? text : `${text} ${m[1]}`;
}

/** "9 days", "1 day", "1.4 years" from a span of calendar days */
export function spanText(days) {
  const n = num(days);
  if (n === null) return '';
  if (n >= 366) return `${(n / 365.25).toFixed(1)} years`;
  return `${n} day${n === 1 ? '' : 's'}`;
}

const yearOf = now => new Date(now).getUTCFullYear();

/** One table row per store, in the service's order (most urgent first). */
export function storeRows(view, now = Date.now()) {
  const year = yearOf(now);
  return list(view?.stores).map(s => {
    const level = s.level in TONE ? s.level : 'check';
    const dated = s.state === 'ok' && s.first_day && s.last_day;   // a store that was not read holds no known days
    // T-3809: the service's own words when it counts sessions ("6 sessions + 3 other days") or finds the store empty by
    // design; else the calendar span
    const held = s.held_text ? String(s.held_text) : dated ? spanText(s.span_days) : null;
    const range = dated
      ? (s.first_day === s.last_day ? dayText(s.last_day, year) : `${dayText(s.first_day, year)} – ${dayText(s.last_day, year)}`) : '';
    const growth = num(s.growth_bytes_per_day);
    const kept = s.kept_forever ? 'Forever' : s.kept_text ? String(s.kept_text) : num(s.kept_days) ? `${s.kept_days} days` : s.kept_limit ? `Up to ${s.kept_limit}` : 'See rule';
    return {
      id: s.id, name: s.name || s.id, level, tone: TONE[level], word: LEVEL_WORD[level],
      held: held || (s.state === 'ok' ? 'Not dated' : '—'), range, size: sizeText(s.bytes),
      growth: growth === null ? '—' : sizeText(growth, {sign: true}),
      kept, why: s.why ? plainText(s.why) : '',
      // a store the nightly snapshot leaves out on purpose says so on its row: a glance word on the face (
      // a few words), the service's sentence (from the store registry) as its tooltip and in the row's detail; '' for a
      // store that is backed up or whose survey did not say
      backupNote: s.in_nightly_snapshot === false ? 'Not in nightly backup' : '',
      backupWhy: s.in_nightly_snapshot === false ? plainText(s.snapshot_note || 'Not in the nightly backup') : '',
      detail: [
        ['Holds', s.holds || '—'],
        ['Where', list(s.where).map(v => `${VOLUME_WORDS[v] || plainText(v)} (${v})`).join(', ') || '—'],
        ['Days held', held ? `${held}${range ? ` (${range})` : ''}${num(s.days_with_data) ? `, ${s.days_with_data} with data` : ''}` : 'no date could be read'],
        ['Days read from', s.dates_from || '—'],
        ['Size', `${sizeText(s.bytes)}${num(s.files) !== null ? ` in ${s.files} file${s.files === 1 ? '' : 's'}` : ''}`],
        ['Growth a day', growth === null ? `unknown (${plainText(s.growth_basis || 'no measurement yet')})` : `${sizeText(growth)} (${plainText(s.growth_basis || '')})`],
        ['Kept', plainText(s.retention || '—')],
        ['Set by', s.retention_setting ? plain(s.retention_setting).text : 'no setting: nothing removes it'],
        ...(s.in_nightly_snapshot === false ? [['Nightly backup', plainText(s.snapshot_note || 'Not in the nightly backup')]]
          : s.in_nightly_snapshot === true ? [['Nightly backup', 'Included']] : []),
        // when the store's own clean-up last ran (the service words it and flags an old, failed or missing run)
        ...(s.last_cleanup ? [['Last clean-up', plainText(s.last_cleanup.text || 'never recorded')],
          ...(s.last_cleanup.by ? [['Cleaned by', plainText(s.last_cleanup.by)]] : [])] : []),
        ...(s.why ? [['Why', plainText(s.why)]] : []),
      ],
    };
  });
}

/** "last good 22 Oct 04:30" (IST) of a copy: the time of its newest good run, else of its newest run */
const backupWhen = row => {
  const at = Date.parse(row.last_ok_at || row.at || '');
  if (!Number.isFinite(at)) return '';
  return `${row.last_ok_at ? 'last good' : 'last run'} ${istDate(at)} ${istClock(at)}`;
};

/** The KPI strip, urgency first: copies, the data drive, the backup drive, what is stored (with the measured age). */
export function storageKpis(view, {now = Date.now(), failed = false, loading = false} = {}) {
  const source = 'operations/storage';
  if (!view) {
    const base = {value: null, help: 'System › Settings reads the storage survey of this machine.', source};
    const reason = failed ? 'the storage view did not answer' : undefined;
    return [
      {id: 'backups', label: 'Backups', ...base, loading: !failed && loading, reason},
      {id: 'drive', label: 'Data drive', ...base, loading: !failed && loading, reason},
      {id: 'backupdrive', label: 'Backup drive', ...base, loading: !failed && loading, reason},
      {id: 'stored', label: 'Stored', ...base, loading: !failed && loading, reason},
    ];
  }
  const backups = list(view.backups);
  const worst = backups[0];
  const bad = backups.filter(b => b.level !== 'ok');
  const kBackups = {
    id: 'backups', label: 'Backups', value: worst ? (bad.length ? worst.word : 'All current') : null,
    change: worst ? (bad.length ? worst.name : `${backups.length} kinds`) : undefined,
    state: worst ? TONE[worst.level] : 'act', reason: worst ? undefined : 'no backup result was read',
    help: 'The after-close copy, the nightly snapshot, the hourly safety copy and the external-drive copy: a failed or old one is act now.',
    source: `${source} backups[]`,
  };
  const disk = id => list(view.disks).find(d => d.id === id);
  const diskKpi = (id, label, help) => {
    const d = disk(id);
    if (!d || num(d.free_bytes) === null) return {id: id === 'backup' ? 'backupdrive' : id, label, value: null, reason: d?.why || 'free space unknown', help, source: `${source} disks[]`, state: 'act'};
    const days = num(d.headroom_days);
    return {id: id === 'backup' ? 'backupdrive' : id, label, value: sizeText(d.free_bytes),
      change: days === null ? 'growth unknown yet' : days > 365 ? 'over a year left' : `~${Math.round(days)} days left`,
      ...(d.measured_at ? {asOf: d.measured_at} : {}),
      state: TONE[d.level] || 'act', help: `${help} Days left = free space / growth a day (${plainText(d.basis || '')}).`, source: `${source} disks[]`};
  };
  const stores = list(view.stores);
  const kStored = {
    id: 'stored', label: 'Stored', value: num(view.total_bytes) !== null ? sizeText(view.total_bytes) : null,
    change: stores.length ? `${stores.length} stores` : undefined, reason: stores.length ? undefined : 'no storage survey yet',
    asOf: view.measured_at || null, staleAfterS: MEASURED_STALE_AFTER_S,
    state: stores.some(s => s.level !== 'ok') ? 'act' : 'ok',
    help: 'Everything the stores below hold, measured by the host every 6 hours (sizes, days, growth).', source: `${source} total_bytes`,
  };
  // T-3889: the drive's own free space (D:), never the virtual disk inside Docker (hundreds of GB free while D: fills)
  return [kBackups, diskKpi('drive', disk('drive')?.name || 'Data drive',
    'The drive that holds the data folders and the Docker and WSL disk files: its own free space.'),
    diskKpi('backup', 'Backup drive', 'The drive that holds the after-close copies and the nightly snapshot.'), kStored];
}

/** The rows of the Backups drawer and of the disks, in the service's order, with the IST time of the last good copy. */
export function backupRows(view) {
  return list(view?.backups).map(b => ({
    id: b.id, name: b.name, word: b.word || LEVEL_WORD[b.level] || '', tone: TONE[b.level] || 'act', why: plainText(b.why || ''),
    what: b.what || '', when: backupWhen(b), detail: b.level === 'ok' ? '' : plainText(b.detail || ''),
  }));
}
/**
 * The disks in the service's order. T-3889: the data drive also names what fills it, biggest first (the disk files and
 * the data folders, in decimal GB as measured), its days left and what the compaction can give back; '' when unmeasured.
 */
export function diskRows(view) {
  return list(view?.disks).map(d => {
    const days = num(d.headroom_days);
    return {id: d.id, name: d.name, tone: TONE[d.level] || 'act', why: plainText(d.why || ''),
      free: sizeText(d.free_bytes), total: sizeText(d.total_bytes), growth: num(d.growth_bytes_per_day) === null ? 'unknown yet' : `${sizeText(d.growth_bytes_per_day)} a day`,
      basis: plainText(d.basis || ''),
      left: days === null ? '' : days > 365 ? 'over a year left' : `about ${Math.round(days)} days left`,
      consumers: list(d.consumers).map(c => ({name: plainText(c.name || ''), size: gbText(c.gb)})),
      giveBack: num(d.slack_gb) ? `${Math.round(d.slack_gb)} GB the compaction can give back` : ''};
  });
}

/** "74.2 GB" from a size the host measured in decimal GB (DockerFootprint.ps1), '—' when it was not measured */
const gbText = v => (num(v) === null ? '—' : `${v.toFixed(1)} GB`);
/**
 * Docker's disk file on the drive against the data it holds, and its weekly compact (the service's disk_files rows):
 * the real file on the data drive and the gap only a compact gives back.
 */
export function diskFileRows(view) {
  return list(view?.disk_files).map(f => {
    const level = levelOf(f.level);
    const compact = f.id === 'compact';
    const ok = Date.parse(f.last_ok_at || '');
    return {
      id: f.id, name: f.name, level, tone: TONE[level], word: LEVEL_WORD[level], why: plainText(f.why || ''),
      value: compact ? (Number.isFinite(ok) ? `${istDate(ok)} ${istClock(ok)}` : 'Never') : gbText(f.file_gb),
      facts: compact ? [num(f.every_days) ? `every ${f.every_days} days` : 'no schedule recorded']
        : [`${gbText(f.data_gb)} data`, `${gbText(f.slack_gb)} to give back`],
    };
  });
}

/** The one line over the table: the service's headline in words, its tone from the overall level. */
export function headline(view) {
  if (!view) return null;
  const level = view.level in TONE ? view.level : 'check';
  return {tone: TONE[level], word: LEVEL_WORD[level], text: plainText(view.headline || ''), problems: list(view.problems).map(p => plainText(p.text))};
}

// the page as cards in vertical columns, ranked by urgency. The service still decides every level and the order inside a
// kind; this only sorts its rows into the few kinds a reader thinks in and puts the cards that need action first.
/** The kinds of store, in the page's order when nothing needs action (one card each). */
export const STORE_KINDS = Object.freeze([
  {id: 'market', title: 'Market data'},
  {id: 'decisions', title: 'Decisions and trades'},
  {id: 'news', title: 'News and AI'},
  {id: 'ops', title: 'Logs and running'},
  {id: 'copies', title: 'Backups and disks'},
]);
/** a store's kind by its id (the survey's store registry ids) */
export const STORE_KIND = Object.freeze({
  'option-chain': 'market', 'live-ticks': 'market', instruments: 'market', 'market-data-archive': 'market',
  'history-days-cache': 'market', 'quote-tapes': 'market', 'live-bars': 'market', 'tick-spool': 'market',
  'minute-history': 'market', 'option-minute-bars': 'market', 'stock-candles': 'market', 'chart-candles': 'market',
  'market-events': 'market', 'backtest-cache': 'market',
  decisions: 'decisions', evidence: 'decisions', 'paper-ledger': 'decisions', trades: 'decisions', 'engine-signals': 'decisions',
  'day-checks': 'decisions',
  'ai-news': 'news', 'ai-knowledge': 'news', 'ai-app': 'news', 'server-news': 'news',
  'operations-log': 'ops', 'operations-archive': 'ops', 'job-history': 'ops', 'session-exports': 'ops',
  'upgrade-copies': 'copies',
});
/** a store the registry above does not name: its kind by the data volume it lives on, else running the system */
const VOLUME_KIND = Object.freeze({
  'insight-data-state': 'market', 'replay-data': 'market', 'server-candles': 'market',
  'orchestrator-state': 'decisions', 'tracker-state': 'decisions', 'aiad-state': 'news',
});
/** Every setting is one card two columns wide, so its groups sit side by side (its layout value, kept here once). */
export const SETTINGS_CARD_COLS = 2;

const RANK = Object.freeze({act: 0, check: 1, ok: 2});
/** service level -> the page's shared urgency (act now / watch / info) */
export const URGENCY = Object.freeze({act: 'act', check: 'watch', ok: 'info'});
const levelOf = v => (v in RANK ? v : 'check');
const worstLevel = levels => levels.reduce((w, l) => (RANK[levelOf(l)] < RANK[w] ? levelOf(l) : w), 'ok');

/** The kind (STORE_KINDS id) of one survey store. */
export function storeKind(store) {
  if (STORE_KIND[store?.id]) return STORE_KIND[store.id];
  for (const v of list(store?.where)) if (VOLUME_KIND[v]) return VOLUME_KIND[v];
  return 'ops';
}

/** A store row's short facts for its card face: days held, how long it is kept, growth a day (a few words each). */
export function storeFacts(row) {
  const held = row.held === '—' ? 'days unknown' : row.held === 'Not dated' ? 'not dated' : row.held === 'empty' ? 'empty now' : `${row.held} held`;
  const kept = row.kept === 'Forever' ? 'kept forever' : row.kept === 'See rule' ? 'kept by its rule' : `kept ${row.kept.replace(/^Up to/, 'up to')}`;
  return [
    {key: 'held', text: held, title: row.range || undefined},
    {key: 'kept', text: kept},
    {key: 'growth', text: row.growth === '—' ? 'growth unknown' : `${row.growth} a day`},
  ];
}

/**
 * The "Act now" list: every copy, disk and store that is not OK, act now first, then check; inside a level copies,
 * then disks, then stores, each in the service's order. Each item: its name, its word and the service's reason (the
 * reason is the tooltip and the drawer, never the card face).
 */
// UI refinement ST4 (review of 16 Nov 2026: the same Old / Failed / Waiting backup rows in two act-now cards):
// `withCopies` false leaves out the backups, disks and disk files when the Backups and disks card shows them (with its
// own urgency), so each problem is listed once.
export function actNowItems(view, now = Date.now(), {withCopies = true} = {}) {
  if (!view) return [];
  const items = [
    ...list(view.backups).map(b => ({kind: 'backup', id: b.id, name: b.name, level: levelOf(b.level),
      word: b.word || LEVEL_WORD[levelOf(b.level)], why: plainText(b.why || ''), when: backupWhen(b)})),
    ...list(view.disks).map(d => ({kind: 'disk', id: d.id, name: d.name, level: levelOf(d.level),
      word: LEVEL_WORD[levelOf(d.level)], why: plainText(d.why || ''), when: ''})),
    ...diskFileRows(view).map(f => ({kind: 'diskfile', id: f.id, name: f.name, level: f.level, word: f.word, why: f.why, when: ''})),
    ...storeRows(view, now).map(r => ({kind: 'store', id: r.id, name: r.name, level: r.level, word: r.word, why: r.why, when: '', row: r})),
  ].filter(i => i.level !== 'ok' && (withCopies || i.kind === 'store'));
  return items.map((it, i) => ({...it, tone: TONE[it.level], order: i}))
    .sort((a, b) => RANK[a.level] - RANK[b.level] || a.order - b.order)
    .map(({order, ...it}) => it);
}

/**
 * The store cards: one per kind that has a store (Backups and disks also when only copies or disks were read), each
 * with its rows in the service's order (with their facts), total size, worst level and urgency; the cards that need
 * action first, then the kinds' own order.
 */
export function storeGroups(view, now = Date.now()) {
  if (!view) return [];
  const stores = list(view.stores);
  const rows = storeRows(view, now);
  const byKind = new Map(STORE_KINDS.map(k => [k.id, {rows: [], bytes: 0}]));
  rows.forEach((r, i) => {
    const g = byKind.get(storeKind(stores[i]));
    g.rows.push({...r, facts: storeFacts(r)});
    g.bytes += num(stores[i].bytes) || 0;
  });
  const backups = backupRows(view), disks = diskRows(view), diskFiles = diskFileRows(view);
  return STORE_KINDS.map((k, order) => {
    const {rows: kindRows, bytes} = byKind.get(k.id);
    const copies = k.id === 'copies';
    if (!kindRows.length && !(copies && (backups.length || disks.length))) return null;
    const level = worstLevel([...kindRows.map(r => r.level),
      ...(copies ? [...list(view.backups).map(b => b.level), ...list(view.disks).map(d => d.level), ...diskFiles.map(f => f.level)] : [])]);
    return {id: k.id, title: k.title, level, urgency: URGENCY[level], rows: kindRows, size: sizeText(bytes),
      ...(copies ? {backups, disks, diskFiles} : {}), order};
  }).filter(Boolean)
    .sort((a, b) => RANK[a.level] - RANK[b.level] || a.order - b.order)
    .map(({order, ...g}) => g);
}
