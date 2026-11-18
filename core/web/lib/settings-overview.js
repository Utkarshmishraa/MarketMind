// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// R-091: "Rules & limits" helpers. The Orchestrator's GET /api/ideas/settings-overview is READ-ONLY: it lists every
// setting that matters with its meaning and effective value. Nothing here edits a setting; nothing is stored in the
// browser. Secrets arrive as "set" / "not set" only and are shown as such.
import { ideasBaseUrl } from './backend-transport';

export const SETTINGS_OVERVIEW_PATH = '/api/ideas/settings-overview';

export async function loadSettingsOverview({ fetchImpl = (...args) => fetch(...args), base = ideasBaseUrl() } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetchImpl(`${base}${SETTINGS_OVERVIEW_PATH}`, { signal: controller.signal });
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : `The ideas service could not list the settings (HTTP ${response.status})`);
    return body;
  } finally {
    clearTimeout(timer);
  }
}
