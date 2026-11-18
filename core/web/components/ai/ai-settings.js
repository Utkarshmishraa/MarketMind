// T-3409 (owner 12 Nov 2026 21:05: "AI should be a separate page not inside system"): which settings are the AI's. The
// AI page shows them (its AI settings card); System › Settings's Every setting lists the rest, so each setting has one
// home. A registry row is the AI's when its id names the AI as a word ("ops.ai_hidden", "rules.pullback_read_ai_limit_seconds",
// "ops.rest_keep_ai_off_days", "ops.aiad_ask_messages_days"); a control row (lib/session-controls.ts buildControls)
// when it is the AI demo switch or the local AI analysis check. Pure.
const AI_ID = /(^|[._])(ai|aiad)([._]|$)/i;
export const AI_CONTROL_IDS = Object.freeze(['ai-hidden', 'ai']);

/** True for a settings-registry row that is the AI's. */
export const isAiSetting = row => AI_ID.test(String(row?.id || ''));
/** True for a control row that is the AI's. */
export const isAiControl = control => AI_CONTROL_IDS.includes(String(control?.id || ''));

/** The settings read split in two: {ai: {rows, controls}, rest: {rows, controls}}. */
export function splitAiSettings(rows = [], controls = []) {
  const r = Array.isArray(rows) ? rows : [], c = Array.isArray(controls) ? controls : [];
  return {ai: {rows: r.filter(isAiSetting), controls: c.filter(isAiControl)},
    rest: {rows: r.filter(x => !isAiSetting(x)), controls: c.filter(x => !isAiControl(x))}};
}
