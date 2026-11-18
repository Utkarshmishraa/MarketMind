// T-1208: the web's ONE config/context read. The Orchestrator (decisions) serves everything the pages label from
// core/config: the session schedule with the schedule reader's day answers, the holiday calendar, the entry rules, the
// quote stale limit, the labelled facts (plan exit, MIS square-off, ban-exempt indices, ...) and the Market insight
// context (core/orchestrator/config_context.py). The web parses no config file: the browser reads it through the
// orchestrator proxy, a page rendered on the server through the internal origin (lib/backend-transport). Machine role and
// the Kite redirect are the web server's environment, not core/config (components/system|settings/server-config.js).
import {ideasBaseUrl} from './backend-transport';
import {getJson} from './get-json';

export const CONFIG_CONTEXT_PATH = '/api/ideas/config-context';

/** The payload; THROWS when it cannot be read (T-1431: a failed read keeps the last good answer and is read again). */
export async function fetchConfigContext({timeoutMs = 15000}: {timeoutMs?: number} = {}): Promise<Record<string, unknown>> {
  // a kept answer at most 0.8 of the shell's 10 s re-read period old (the SHARE_OF_PERIOD rule)
  const body = await getJson(`${ideasBaseUrl()}${CONFIG_CONTEXT_PATH}`, {timeoutMs, maxAgeMs: 8_000});
  if (!body || typeof body !== 'object') throw new Error('config context unreadable');
  return body;
}

/** What a page renders when the read failed: every value unknown (the page shows UNAVAILABLE), never a guess. */
export const UNREAD_CONFIG = Object.freeze({schedule: null, calendar: null, rules: {lastEntry: null},
  staleSeconds: null, facts: {}, insight: null, problems: ['config/context unreadable (ideas service)'], loadedAt: null});

/** Server render: the payload, or UNREAD_CONFIG when the Orchestrator does not answer within 5 s. */
export async function loadConfigContext(): Promise<Record<string, unknown>> {
  try { return await fetchConfigContext({timeoutMs: 5000}); } catch { return UNREAD_CONFIG; }
}
