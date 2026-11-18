// R-091: "Rules & limits" helpers. The Orchestrator's GET /api/ideas/settings-overview is READ-ONLY: it lists every
// setting that matters with its meaning and effective value. Nothing here edits a setting; nothing is stored in the
// browser. Secrets arrive as "set" / "not set" only and are shown as such.
import { ideasBaseUrl } from './backend-transport';

export const SETTINGS_OVERVIEW_PATH = '/api/ideas/settings-overview';

type Fetch = (url: string, init?: RequestInit) => Promise<Response>;
export async function loadSettingsOverview({ fetchImpl = (url, init) => fetch(url, init), base = ideasBaseUrl() }: {fetchImpl?: Fetch; base?: string} = {}) {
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
