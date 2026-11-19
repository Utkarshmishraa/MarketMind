// the System mappers. They turn the read bodies (/api/ideas/settings-overview, the broker accounts)
// into the words and groups the page shows.
// Formatting and grouping only: every status, value and time arrives from the server; nothing here decides a state.
import {anchoredTime, enforcementChip, gateBlock, plainWords} from '@/components/settings/model';
import {readableValue} from './setting-value';

export const displayWords = value => plainWords(String(value ?? '')).text;
// UI refinement ST6 / A2 (review of 16 Nov 2026: "limits 16 / ops 119 / rules 141 / data 66 / engine 20", "rules 1 / ops
// 6"): the settings registry's groups in plain words (the registry class stays in the row's tooltip)
export const GROUP_WORDS = Object.freeze({limits: 'Risk limits', ops: 'Jobs and machine', rules: 'Alert rules', data: 'Data',
  engine: 'Idea engine', alerts: 'Alerts', safety: 'Safety', ui: 'Screens', ai: 'AI', backtest: 'Research', research: 'Research'});
export const groupWords = group => GROUP_WORDS[String(group || '').toLowerCase()] || displayWords(group);

/** One setting's value in plain words: secrets only as set / not set; anchored times with their clock in the tooltip. */
export function settingValue(row) {
  if (row?.secret) return {text: row.secret_set ? 'set' : 'not set', lines: null, title: ''};
  const anchored = anchoredTime(row);
  if (anchored.title) return {text: displayWords(`${anchored.text}${anchored.when ? ` ${anchored.when}` : ''}`), lines: null, title: anchored.title};
  // the real value (an object or a list) is shown in plain words; the server's display string is a cut-off JSON
  // copy of it, used only for plain values
  const raw = row?.value !== null && typeof row?.value === 'object' ? row.value : (row?.display ?? row?.value);
  if (raw === null || raw === undefined || raw === '') return {text: 'Not recorded', lines: null, title: ''};
  // T-4218 (AI settings rows 'not set · Blocks'): the ideas service read no value for this setting and the registry holds
  // no default for it; the row says that, never a bare 'not set' beside a claim of what it does
  if (raw === 'not set' && !row?.secret) {
    // T-3814 reopened (AI page 19 Nov: four rows 'not set'): the registry's default is what runs when the file does not set it
    const fallback = row?.default;
    if (fallback !== null && fallback !== undefined && fallback !== '') {
      const shown = row?.unit === '0 or 1' ? (String(fallback) === '1' ? 'On' : 'Off') : withUnit(displayWords(String(fallback)), row?.unit);
      return {text: `${shown} by default (the settings file does not set it)`, lines: null, title: ''};
    }
    return {text: row?.origin === 'missing from file' ? 'Missing from its settings file' : 'Not set · no default is recorded for it', lines: null, title: ''};
  }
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
  // T-3964 (AI page: 'the stated time limit for the AI 120', 'not visible here (documented default: 30)'): a plain value
  // carries the registry's unit, and a value this service cannot read says its default in words
  const unseen = typeof raw === 'string' ? /^not visible here \(documented default: (.*)\)$/.exec(raw) : null;
  if (unseen) return {text: `${withUnit(displayWords(unseen[1]), row?.unit)} by default (the live value is not read here)`, lines: null, title: ''};
  return {text: withUnit(displayWords(readableValue(raw).text), row?.unit), lines: null, title: ''};
}

/** "120" + "seconds" -> "120 seconds"; only a plain number takes the unit. */
export const withUnit = (text, unit) => (unit && /^-?\d[\d,.]*$/.test(String(text)) ? `${text} ${displayWords(unit)}` : text);

// T-3963 ('Stock in play: news in the last hours (advisory, RESEARCH)'): the registry's provenance word in a label reads
// as a word, not as a shouted code
export const settingLabel = row => displayWords(String(row?.label || row?.name || row?.key || row?.id || 'Setting').replace(/[._-]+/g, ' ')
  .replace(/\b(RESEARCH|ADVISORY)\b/g, w => w.toLowerCase()));

/** A setting row as the page shows it: label, value text or lines, the hover (anchored time, source) and its
 *  enforcement chip (never overridable, override with a written reason, advisory, not enforced...). */
export function settingRow(row, index, group, gate = null) {
  const {text, lines, title} = settingValue(row);
  return {
    key: row.id || row.key || `${group}-${index}`, label: settingLabel(row), meaning: row.meaning ? displayWords(row.meaning) : undefined,
    text, lines, hover: [title, row?.where ? `From ${row.where}` : ''].filter(Boolean).join('\n') || undefined,
    evidence: Array.isArray(row?.evidence) ? row.evidence : [],   // shown as source links under the value
    chip: row?.id ? enforcementChip(row, gate) : null,
  };
}

/** a control (lib/session-controls.ts buildControls: the alerts-per-day cap, the signal engine...) as a row of
 *  Every setting; a writable control carries its choices (the alerts-per-day cap) or its input kind (the
 *  daily-loss limit in rupees). */
export function controlRow(c) {
  // T-3964: a live switch's select already shows its value; the text beside it is only when and by whom it changed
  const text = c.writable && c.switchName && c.note ? c.note : c.value;
  return {key: `control-${c.id}`, label: displayWords(c.name), text: displayWords(text), lines: null, meaning: displayWords(c.affects),
    hover: c.change ? `Change: ${displayWords(c.change)}` : undefined, evidence: [], chip: null,
    control: c.writable ? {id: c.id, choices: c.choices || [], selected: c.selected ?? '', input: c.input || null,
      switchName: c.switchName || null, labels: c.labels || null} : null};   // a live switch and its choice words
}

export const CONTROLS_GROUP = 'Controls';

/**
 * Every setting, filtered by the search text (group, label, name, description, value or chip) and grouped in server
 * order; the controls are the first group.
 */
export function settingsGroups(rows, query = '', controls = []) {
  const needle = String(query || '').trim().toLowerCase();
  const list = Array.isArray(rows) ? rows : [];
  const gate = gateBlock(list);
  const hit = parts => parts.join(' ').toLowerCase().includes(needle);
  const out = [];
  const shownControls = (Array.isArray(controls) ? controls : []).filter(c => hit([CONTROLS_GROUP, c.name, c.value, c.affects, c.change]));
  if (shownControls.length) out.push({group: CONTROLS_GROUP, title: CONTROLS_GROUP, rows: shownControls.map(controlRow)});
  const grouped = new Map();
  // T-3964 ('Hide AI for a demo' twice: the live switch under Controls and its registry row under Jobs and machine): a
  // registry row that a control already shows is listed once, as the control
  const controlNames = new Set((Array.isArray(controls) ? controls : []).map(c => String(c?.name || '').trim().toLowerCase()).filter(Boolean));
  for (const row of list) {
    if (controlNames.has(String(row?.label || '').trim().toLowerCase())) continue;
    const chip = row?.id ? enforcementChip(row, gate).label : '';
    if (!hit([row.group, row.category, settingLabel(row), row.label, row.name, row.key, row.id, row.description, settingValue(row).text, chip])) continue;
    const group = row.group || row.category || 'Other settings';
    grouped.set(group, [...(grouped.get(group) || []), row]);
  }
  return [...out, ...[...grouped.entries()].map(([group, items]) => ({group, title: groupWords(group), rows: items.map((row, i) => settingRow(row, i, group, gate))}))];
}

/** System › Kite and accounts: the broker accounts grouped by broker; an unreadable body is empty. */
export function accountsView(accounts) {
  const list = Array.isArray(accounts) ? accounts : [];
  const brokerGroups = {};
  for (const account of list) (brokerGroups[account.broker || 'unknown'] ||= []).push(account);
  return {accounts: list, brokerGroups};
}
