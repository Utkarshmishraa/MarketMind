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
  VALIDATED: 'A person chose this value. It does NOT mean the value works or was tested against results.',
  UNVALIDATED: 'Not yet validated against recorded results.',
  UNCALIBRATED: 'A starting value that nothing has been fitted to.',
  DECISION_PENDING: 'Waiting for your decision.',
  NOT_APPLICABLE: 'Operations setting: validation does not apply.',
};

export const STATUS_LABEL = {
  VALIDATED: 'chosen, not tested', UNVALIDATED: 'unvalidated', UNCALIBRATED: 'uncalibrated', DECISION_PENDING: 'decision pending', NOT_APPLICABLE: 'n/a',
};

// S-030..032 / T-363: what the CODE does with a setting. The value comes from the registry field `enforcement`
// (never from a map kept here), so a setting no code reads can never look like a protection.
export const ENFORCEMENT_LABEL = { ENFORCED: 'enforced', ADVISORY: 'advisory only', NOT_ENFORCED: 'NOT enforced' };
export const ENFORCEMENT_HELP = {
  ENFORCED: 'Code reads this value and acts on it (blocks, limits, schedules or delivers).',
  ADVISORY: 'Code reads this value only to warn, label, order or display. Nothing is blocked by it.',
  NOT_ENFORCED: 'No code reads this value, or no blocking path does. Changing it changes nothing: it is not a protection.',
};

/** 'Read by code: yes / no', derived from the registry field (null when the field is missing). */
export function readByCode(row) {
  if (!row || !ENFORCEMENT_LABEL[row.enforcement]) return null;
  return row.enforcement === 'NOT_ENFORCED' ? 'no' : 'yes';
}

export function decidedByLabel(row) {
  return row?.decided_by === 'USER' ? 'you' : 'the architect';
}

/** Chips shown on a row, most important first. */
export function rowChips(row) {
  const chips = [];
  if (row.changed_since_last_release) chips.push({ key: 'changed', label: 'changed since last release', tone: 'warn' });
  if (row.changed_since_start) chips.push({ key: 'edited', label: 'edited since start, restart needed', tone: 'warn' });
  if (row.differs_from_default) chips.push({ key: 'differs', label: 'differs from default', tone: 'warn' });
  if (ENFORCEMENT_LABEL[row.enforcement]) {
    chips.push({ key: 'enforcement', label: ENFORCEMENT_LABEL[row.enforcement], tone: row.enforcement === 'ENFORCED' ? 'ok' : row.enforcement === 'NOT_ENFORCED' ? 'warn' : 'plain', title: `${ENFORCEMENT_HELP[row.enforcement]}${row.enforcement_evidence ? ` Evidence: ${row.enforcement_evidence}` : ''}` });
  } else {
    chips.push({ key: 'enforcement', label: 'enforcement unknown', tone: 'warn', title: 'The registry does not say whether code uses this setting; do not treat it as a protection.' });
  }
  // A VALIDATED status means only "a person chose it": never a green pass mark.
  if (row.status && row.status !== 'NOT_APPLICABLE') chips.push({ key: 'status', label: row.status === 'VALIDATED' ? `set by ${decidedByLabel(row)}` : (STATUS_LABEL[row.status] || String(row.status).toLowerCase()), tone: 'plain', title: STATUS_HELP[row.status] });
  return chips;
}

/** Search across label, meaning, id, value and where it lives; optional group filter ('all' = every group). */
export function filterRows(rows, { query = '', group = 'all' } = {}) {
  const terms = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
  return (rows || []).filter((row) => {
    if (group !== 'all' && row.group !== group) return false;
    if (!terms.length) return true;
    const hay = [row.label, row.meaning, row.id, row.display, row.where, row.status, row.risk_class, row.decided_by, row.enforcement].join(' ').toLowerCase();
    return terms.every((term) => hay.includes(term));
  });
}

export function groupRows(rows, groups) {
  return (groups || []).map((g) => ({ ...g, rows: (rows || []).filter((r) => r.group === g.id) })).filter((g) => g.rows.length);
}
