// T-1227: the System overview's mapper. It turns the read bodies (GET /system/links, /api/orchestrator/batch-health,
// /api/orchestrator/settings-overview, /api/orchestrator/risk-budget) into the words, groups and stamps the page shows.
// Formatting and grouping only: every status, value and time arrives from the server; nothing here decides a state.
import {istStamp} from '@/lib/ist-format';
import {serviceLabel} from '@/lib/service-labels';
import {banListHint} from '@/lib/batch-health';
import {UNAVAILABLE, anchoredTime, baseLine, frozenAt, plainWords} from '@/components/settings/model';
import {readableValue} from './setting-value';

export const displayWords = value => plainWords(String(value ?? '')).text;

/** One setting's value in plain words: secrets only as set / not set; anchored times with their clock in the tooltip. */
export function settingValue(row) {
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
}

export const settingLabel = row => displayWords(String(row?.label || row?.name || row?.key || row?.id || 'Setting').replace(/[._-]+/g, ' '));
export const jobTone = status => (/^(SUCCESS|OK|PASS)/i.test(String(status || '')) ? 'ok' : /FAIL|ERROR/i.test(String(status || '')) ? 'critical' : 'action');

/** A setting row as the page shows it: label, value text or lines, and the hover (anchored time, source). */
export function settingRow(row, index, group) {
  const {text, lines, title} = settingValue(row);
  return {
    key: row.id || row.key || `${group}-${index}`, label: settingLabel(row), meaning: row.meaning ? displayWords(row.meaning) : undefined,
    text, lines, hover: [title, row?.where ? `From ${row.where}` : ''].filter(Boolean).join('\n') || undefined,
  };
}

/** Settings filtered by the search text (group, label, name, description or value) and grouped in server order. */
export function settingsGroups(rows, query = '') {
  const needle = String(query || '').trim().toLowerCase();
  const grouped = new Map();
  for (const row of Array.isArray(rows) ? rows : []) {
    const haystack = [row.group, row.category, settingLabel(row), row.label, row.name, row.key, row.id, row.description, settingValue(row).text];
    if (!haystack.join(' ').toLowerCase().includes(needle)) continue;
    const group = row.group || row.category || 'Other settings';
    grouped.set(group, [...(grouped.get(group) || []), row]);
  }
  return [...grouped.entries()].map(([group, list]) => ({group, title: displayWords(group), rows: list.map((row, i) => settingRow(row, i, group))}));
}

/** One service check: a dot, its name and, only when it is not UP / DEGRADED, its status word. */
export function serviceRow(item) {
  const status = String(item?.status || 'UNKNOWN');
  return {
    key: item?.name, name: displayWords(serviceLabel(item?.name)), status: status.toLowerCase(),
    word: ['UP', 'DEGRADED'].includes(item?.status) ? '' : displayWords(item?.status === 'NOT_DEPLOYED' ? 'Not deployed' : item?.status || 'Unknown'),
    ms: item?.ms != null ? `${item.ms} ms` : null,
    title: [item?.status, item?.description ? displayWords(item.description) : ''].filter(Boolean).join(': ') || undefined,
  };
}

/** One nightly job: its name, status word and tone, and the last run in IST (the server's own field names). */
export function jobRow(job) {
  const name = job?.job || job?.name || job?.id;
  const ran = job?.finished_at || job?.last_run_at || job?.started_at;
  return {
    key: `${name}-${job?.session || ''}`, name: displayWords(String(name || 'Job').replace(/_/g, ' ')),
    status: displayWords(job?.status || 'Status unavailable'), tone: jobTone(job?.status),
    ran: ran ? `Last run ${istStamp(ran)}` : 'Last run not recorded', ranTitle: ran ? `Last run ${istStamp(ran)}` : undefined,
  };
}

/** The overview's services, jobs, warnings and per-section read stamps. */
export function overviewView({links = null, batch = null, settings = null} = {}) {
  const stale = (batch?.alerts || []).find(alert => alert.kind === 'BACKTEST_RESULTS_STALE');
  return {
    services: (Array.isArray(links?.items) ? links.items : []).map(serviceRow),
    jobs: (batch?.jobs || []).map(jobRow),
    settingsRows: Array.isArray(settings?.settings) ? settings.settings : [],
    staleBacktest: stale ? {text: stale.summary || 'Backtest results are stale.', title: stale.message || undefined} : null,
    missingBanList: Boolean(banListHint(batch)),
    stamps: {
      health: batch?.observed_at || batch?.as_of || null,
      jobs: batch?.observed_at || links?.observed_at || links?.as_of || null,
      settings: settings?.generated_at || settings?.observed_at || null,
    },
  };
}

/** "Read <IST time>" for a section's freshness, or that the read time is unknown. */
export function freshness(value) {
  return value ? {text: `Read ${istStamp(value)}`, title: `Read ${istStamp(value)}`} : {text: 'Freshness unavailable', title: 'Read time not available'};
}

/** The start-of-day cash line from GET /api/orchestrator/risk-budget (or why it is unavailable). */
export function cashLine(budget, error = '') {
  if (!budget) return `${UNAVAILABLE}${error ? `: ${error}` : ''}`;
  if (budget.equity == null) return `${UNAVAILABLE}: ${budget.unavailable?.base || 'not read yet'}`;
  return `${baseLine(budget)}${frozenAt(budget) ? ` · read ${frozenAt(budget)}` : ''}`;
}

/** When a group of reads last settled (ISO), once every one of them has answered or failed; null before that. */
export function readStamp(queries) {
  if (!queries.length || queries.some(q => q.status === 'pending' && q.fetchStatus !== 'idle')) return null;
  const at = Math.max(...queries.map(q => Math.max(q.dataUpdatedAt || 0, q.errorUpdatedAt || 0)));
  return at ? new Date(at).toISOString() : null;
}

/** System › Accounts: the broker accounts grouped by broker and the System status rows; an unreadable body is empty. */
export function accountsView(accounts, settingsView) {
  const list = Array.isArray(accounts) ? accounts : [];
  const brokerGroups = {};
  for (const account of list) (brokerGroups[account.broker || 'unknown'] ||= []).push(account);
  return {accounts: list, sysSettings: Array.isArray(settingsView?.settings) ? settingsView.settings : [], brokerGroups};
}
