// R-091: "Rules & limits" helpers. The Orchestrator's GET /api/orchestrator/settings-overview is READ-ONLY: it lists every
// setting that matters with its meaning and effective value. Nothing here edits a setting; nothing is stored in the
// browser. Secrets arrive as "set" / "not set" only and are shown as such.
import { orchestratorBaseUrl } from './backend-transport';

export const SETTINGS_OVERVIEW_PATH = '/api/orchestrator/settings-overview';
export const READ_ONLY_BANNER = 'Settings are changed through the validated route, not here.';

export async function loadSettingsOverview({ fetchImpl = (...args) => fetch(...args), base = orchestratorBaseUrl() } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetchImpl(`${base}${SETTINGS_OVERVIEW_PATH}`, { signal: controller.signal });
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : `The Orchestrator could not list the settings (HTTP ${response.status})`);
    return body;
  } finally {
    clearTimeout(timer);
  }
}

export const STATUS_HELP = {
  VALIDATED: 'Checked or decided by you; not an open question.',
  UNVALIDATED: 'Not yet validated against recorded results.',
  UNCALIBRATED: 'A starting value that nothing has been fitted to.',
  DECISION_PENDING: 'Waiting for your decision.',
  NOT_APPLICABLE: 'Operations setting: validation does not apply.',
};

export const STATUS_LABEL = {
  VALIDATED: 'validated', UNVALIDATED: 'unvalidated', UNCALIBRATED: 'uncalibrated', DECISION_PENDING: 'decision pending', NOT_APPLICABLE: 'n/a',
};

/** Chips shown on a row, most important first. */
export function rowChips(row) {
  const chips = [];
  if (row.changed_since_last_release) chips.push({ key: 'changed', label: 'changed since last release', tone: 'warn' });
  if (row.changed_since_start) chips.push({ key: 'edited', label: 'edited since start, restart needed', tone: 'warn' });
  if (row.differs_from_default) chips.push({ key: 'differs', label: 'differs from default', tone: 'warn' });
  if (row.status && row.status !== 'NOT_APPLICABLE') chips.push({ key: 'status', label: STATUS_LABEL[row.status] || String(row.status).toLowerCase(), tone: row.status === 'VALIDATED' ? 'ok' : 'plain', title: STATUS_HELP[row.status] });
  return chips;
}

/** Search across label, meaning, id, value and where it lives; optional group filter ('all' = every group). */
export function filterRows(rows, { query = '', group = 'all' } = {}) {
  const terms = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
  return (rows || []).filter((row) => {
    if (group !== 'all' && row.group !== group) return false;
    if (!terms.length) return true;
    const hay = [row.label, row.meaning, row.id, row.display, row.where, row.status, row.risk_class, row.decided_by].join(' ').toLowerCase();
    return terms.every((term) => hay.includes(term));
  });
}

export function groupRows(rows, groups) {
  return (groups || []).map((g) => ({ ...g, rows: (rows || []).filter((r) => r.group === g.id) })).filter((g) => g.rows.length);
}
