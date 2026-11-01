// T-1516 (owner 23 Oct 22:50: "we are not getting any details on how data storage is working, how many days of data is
// being stored, all those details are missing on System"): System › Storage, the pure view model of
// GET /api/operations/storage (core/orchestrator/storage_view.py). The service decides every state (act now / check / ok),
// the order (most urgent first), the growth and the headroom; this file only formats them in words (lib/plain-words); the
// measured time goes to the KPI strip as asOf, so the one age rule applies (T-1445: a fresh value shows no age). Unit-tested in
// tests/t1516-storage-model.test.js; the page is StorageView.jsx.
import {plain, plainText} from '@/lib/plain-words';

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

const unitText = (v, unit) => `${Math.abs(v) >= 100 ? Math.round(v) : v.toFixed(1)} ${unit}`;
/** "1.4 GB", "85.8 MB", "175 MB", "12 KB"; null -> "—" (three figures at most, so a KPI value never cuts off) */
export function sizeText(bytes) {
  const n = num(bytes);
  if (n === null) return '—';
  const abs = Math.abs(n);
  if (abs >= 2 ** 30) return unitText(n / 2 ** 30, 'GB');
  if (abs >= 2 ** 20) return unitText(n / 2 ** 20, 'MB');
  if (abs >= 2 ** 10) return `${Math.round(n / 2 ** 10)} KB`;
  return `${Math.round(n)} B`;
}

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
    const held = dated ? spanText(s.span_days) : null;
    const range = dated
      ? (s.first_day === s.last_day ? dayText(s.last_day, year) : `${dayText(s.first_day, year)} – ${dayText(s.last_day, year)}`) : '';
    const growth = num(s.growth_bytes_per_day);
    const kept = s.kept_forever ? 'Forever' : num(s.kept_days) ? `${s.kept_days} days` : s.kept_limit ? `Up to ${s.kept_limit}` : 'See rule';
    return {
      id: s.id, name: s.name || s.id, level, tone: TONE[level], word: LEVEL_WORD[level],
      held: held || (s.state === 'ok' ? 'Not dated' : '—'), range, size: sizeText(s.bytes),
      growth: growth === null ? '—' : `${growth >= 0 ? '+' : ''}${sizeText(growth)}`,
      kept, why: s.why ? plainText(s.why) : '',
      // T-1558: a store the nightly snapshot leaves out on purpose says so on its row: a glance word on the face (T-2532:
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
        // T-1551: when the store's own clean-up last ran (the service words it and flags an old, failed or missing run)
        ...(s.last_cleanup ? [['Last clean-up', plainText(s.last_cleanup.text || 'never recorded')],
          ...(s.last_cleanup.by ? [['Cleaned by', plainText(s.last_cleanup.by)]] : [])] : []),
        ...(s.why ? [['Why', plainText(s.why)]] : []),
      ],
      settingTitle: s.retention_setting || undefined,
    };
  });
}

const IST_WHEN = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
/** "last good 22 Oct 04:30" (IST) of a copy: the time of its newest good run, else of its newest run */
const backupWhen = row => {
  const at = Date.parse(row.last_ok_at || row.at || '');
  if (!Number.isFinite(at)) return '';
  return `${row.last_ok_at ? 'last good' : 'last run'} ${IST_WHEN.format(at).replace(',', '')}`;
};

/** The KPI strip, urgency first: copies, the Docker disk, the backup drive, what is stored (with the measured age). */
export function storageKpis(view, {now = Date.now(), failed = false, loading = false} = {}) {
  const source = 'operations/storage';
  if (!view) {
    const base = {value: null, help: 'System › Storage reads the storage survey of this machine.', source};
    const reason = failed ? 'the storage view did not answer' : undefined;
    return [
      {id: 'backups', label: 'Backups', ...base, loading: !failed && loading, reason},
      {id: 'docker', label: 'Docker data disk', ...base, loading: !failed && loading, reason},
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
  return [kBackups, diskKpi('docker', 'Docker data disk', 'The disk the data volumes live on.'),
    diskKpi('backup', 'Backup drive', 'The drive that holds the after-close copies and the nightly snapshot.'), kStored];
}

/** The rows of the Backups drawer and of the disks, in the service's order, with the IST time of the last good copy. */
export function backupRows(view) {
  return list(view?.backups).map(b => ({
    id: b.id, name: b.name, word: b.word || LEVEL_WORD[b.level] || '', tone: TONE[b.level] || 'act', why: plainText(b.why || ''),
    what: b.what || '', when: backupWhen(b), detail: b.level === 'ok' ? '' : plainText(b.detail || ''),
  }));
}
export function diskRows(view) {
  return list(view?.disks).map(d => ({id: d.id, name: d.name, tone: TONE[d.level] || 'act', why: plainText(d.why || ''),
    free: sizeText(d.free_bytes), total: sizeText(d.total_bytes), growth: num(d.growth_bytes_per_day) === null ? 'unknown yet' : `${sizeText(d.growth_bytes_per_day)} a day`,
    basis: plainText(d.basis || '')}));
}

/** The one line over the table: the service's headline in words, its tone from the overall level. */
export function headline(view) {
  if (!view) return null;
  const level = view.level in TONE ? view.level : 'check';
  return {tone: TONE[level], word: LEVEL_WORD[level], text: plainText(view.headline || ''), problems: list(view.problems).map(p => plainText(p.text))};
}
