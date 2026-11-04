// T-397 teaching layer; T-2507: what is left is the words for System › Storage and settings (what each enforcement chip
// means and the release rule built from the registry rows). Teaching text never approves, ranks or recommends.

/** What each enforcement chip on Every setting means (owner R-105: no ticket ids on screen). */
export const CHIP_GLOSSARY = [
  ['ENFORCED · never overridable', 'A gate that blocks with no override.', 'fo_ban, quote_vs_levels, expiry and market_session (risk.yaml idea_gate.non_overridable_checks).', 'risk.yaml'],
  ['ENFORCED · override with written reason', 'A gate that blocks unless you write a reason.', 'The reason has a minimum length (risk.yaml idea_gate.min_override_chars) and is logged and reviewed; e.g. the chase limit or the spread.', 'risk.yaml'],
  ['Advisory', 'Shown, never blocks.', 'Information only: it gates nothing.', 'owner decision: personal limits are advisory'],
  ['Not enforced', 'Shown, and not a protection.', 'No code reads it, or no blocking path does; changing it changes nothing.', 'settings_registry.yaml enforcement'],
];

/**
 * The release rule, ONE text (the glossary; the footer only points at the freeze). The freeze bounds are read from
 * deploy/ops.conf FREEZE_START / FREEZE_END through the settings registry rows ops.freeze_start / ops.freeze_end (the
 * values the deploy tools refuse on), never typed here. G9: a bound is a schedule anchor (SEGMENT.open|close+-Nm,
 * resolved per day by core/market_schedule.py) or an IST HH:MM.
 */
const SEGMENT_WORDS = {CM_CAS: 'cash', CM: 'cash', FO: 'F&O'};
export function freezeBoundWords(value) {
  const v = String(value ?? '').trim();
  if (/^\d{2}:\d{2}$/.test(v)) return `${v} IST`;
  const m = /^([A-Z_]+)\.(open|close)(?:([+-])(\d+)m)?$/.exec(v);
  if (!m || !SEGMENT_WORDS[m[1]]) return null;
  const at = `the ${SEGMENT_WORDS[m[1]]} ${m[2]}`;
  return m[3] && Number(m[4]) ? `${Number(m[4])} min ${m[3] === '-' ? 'before' : 'after'} ${at}` : at;
}
/** The freeze window in words ("from X to Y") from the registry rows, or null when a bound is missing or unreadable.
 * The ONE reader of ops.freeze_start / ops.freeze_end in the web app (the glossary and the Development handoff, T-1826). */
export function freezeWindowWords(rows) {
  const byId = Object.fromEntries((rows || []).filter(r => r && r.id).map(r => [r.id, r]));
  const start = freezeBoundWords(byId['ops.freeze_start']?.value), end = freezeBoundWords(byId['ops.freeze_end']?.value);
  return start && end ? `from ${start} to ${end}` : null;
}
/** T-1819: the clock times the server resolved for the next session (market_schedule), "today 08:15 to 15:45 IST". */
function freezeClockWords(rows) {
  const byId = Object.fromEntries((rows || []).filter(r => r && r.id).map(r => [r.id, r]));
  const at = (id) => byId[id]?.resolved?.fields?.['']?.time || null;
  const start = at('ops.freeze_start'), end = at('ops.freeze_end');
  if (!start || !end) return null;
  const day = byId['ops.freeze_start'].resolved.session_is_today ? 'today' : 'next session';
  return `${day} ${start} to ${end} IST`;
}
export function releaseRule(rows) {
  const window = freezeWindowWords(rows), clock = window && freezeClockWords(rows);
  const freeze = window ? `No changes ${window} on trading days${clock ? ` (${clock})` : ''}`
    // T-1819: honest words when the window did not reach this page; the schedule then holds the whole trading day
    : 'No changes during the trading-day freeze (its times did not reach this page, so the whole trading day counts as frozen)';
  return {
    term: 'Release window',
    plain: `${freeze}; releases any other time, after the release checks pass.`,
    product: 'The deploy tools refuse inside the freeze; only an urgent fix goes through the hotfix lane. A special session such as Muhurat is frozen for its whole span.',
    source: 'deploy/ops.conf FREEZE_START / FREEZE_END, resolved each day by the session schedule; docs/PROCESS.md',
  };
}

/** The words of Every setting: the chip meanings plus the release rule built from the registry rows. */
export function glossaryItems(rows) {
  const r = releaseRule(rows);
  return [...CHIP_GLOSSARY, [r.term, r.plain, r.product, r.source]];
}
