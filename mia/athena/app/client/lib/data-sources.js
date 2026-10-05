// T-192 (T-150 phase 2): data-source selector helpers.
// The selection lives server-side in MIA's Insight data service (:8004, `/api/sources`, T-150 phase 1).
// The browser reaches it only through this app's own `/api/data-sources` route handler; it never calls a
// broker and never stores the choice in localStorage.

export const DATA_SOURCES_PATH = '/api/data-sources';

export const KITE = 'KITE';
export const INSIGHT_REMOTE = 'INSIGHT_REMOTE';

// Display order and plain-language names for the backend data types (insight_data/providers.py DATA_TYPES).
export const FAMILIES = [
  {key: 'indices', label: 'Index quotes', detail: 'Index levels, India VIX and breadth (dashboard index strip)'},
  {key: 'option_chain', label: 'Option chain', detail: 'Chain plus everything derived from it: OI analytics, active strikes, PCR, max pain'},
  {key: 'history', label: 'Candles', detail: 'Option candles with OI (intraday history)'},
  {key: 'instruments', label: 'Contract facts', detail: 'Lot size, strike step, expiries'},
];

export const PROVIDER_LABELS = {
  [KITE]: {short: 'Kite', long: 'Kite via MIA Insight data (:8004)', tone: 'live'},
  [INSIGHT_REMOTE]: {short: 'Remote Insight', long: 'Remote Insight server (Fyers-backed reference)', tone: 'remote'},
};

export const SWITCH_WARNING = 'Switching changes where this data comes from for every MIA screen and the Orchestrator. '
  + 'Derived data (OI analytics, active strikes, PCR, max pain) is rebuilt from the chosen source; sources are never mixed '
  + 'and there is no automatic fallback, so a failing source shows an error naming it. Recorded snapshots stay Kite data. '
  + 'Remote Insight is a reference feed and is labelled REMOTE wherever it is shown.';

export function providerLabel(name) {
  return PROVIDER_LABELS[name] || {short: String(name || 'Unknown'), long: String(name || 'Unknown provider'), tone: 'unknown'};
}

/** Why a provider cannot be chosen for a data type, or '' when it can. Mirrors SourceRouter.select's checks. */
export function unavailableReason(provider, dataType) {
  if (!provider) return 'Provider not reported by the Insight data service';
  if (!(provider.supports || []).includes(dataType)) return `${providerLabel(provider.name).short} does not provide this data`;
  if (provider.configured === false) return provider.last_error || `${providerLabel(provider.name).short} is not configured`;
  return '';
}

/** Health text for a provider: '' when healthy. Unhealthy providers can still be chosen (the backend allows it
 * and returns a warning), but the UI says so before the switch. */
export function healthNote(provider) {
  if (!provider) return 'Not reported';
  if (provider.healthy) return '';
  return provider.last_error || (provider.logged_in === false ? 'Not logged in' : 'Feed not authenticated or unreachable');
}

/** Normalise the `/api/sources` payload into one row per family. Unknown data types from a newer backend are
 * appended after the known ones so nothing is hidden. */
export function buildRows(payload) {
  if (!payload || typeof payload !== 'object') return [];
  const providers = Array.isArray(payload.providers) ? payload.providers : [];
  const selection = payload.selection || {};
  const types = payload.data_types || {};
  const known = FAMILIES.filter(f => f.key in types || f.key in selection);
  const extra = Object.keys(types).filter(k => !FAMILIES.some(f => f.key === k))
    .map(k => ({key: k, label: k.replace(/_/g, ' '), detail: String(types[k] || '')}));
  return [...known, ...extra].map(family => {
    const current = selection[family.key] || null;
    const currentProvider = providers.find(p => p.name === current) || null;
    return {
      ...family,
      detail: types[family.key] || family.detail,
      current,
      isDefault: payload.default ? payload.default[family.key] === current : current === KITE,
      currentHealth: healthNote(currentProvider),
      options: providers.map(p => ({
        name: p.name,
        label: providerLabel(p.name).long,
        disabledReason: unavailableReason(p, family.key),
        healthNote: healthNote(p),
      })),
    };
  });
}

/** Validate a selection request before it leaves the browser (the route handler and backend check again). */
export function validSelection(dataType, provider) {
  return typeof dataType === 'string' && /^[a-z_]{1,40}$/.test(dataType)
    && typeof provider === 'string' && /^[A-Z_]{1,40}$/.test(provider);
}

async function readJson(response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || body.message || `HTTP ${response.status}`);
  return body;
}

export async function fetchDataSources(fetcher = fetch) {
  return readJson(await fetcher(DATA_SOURCES_PATH, {cache: 'no-store'}));
}

export async function selectDataSource(dataType, provider, fetcher = fetch) {
  if (!validSelection(dataType, provider)) throw new Error('Invalid data source selection');
  return readJson(await fetcher(DATA_SOURCES_PATH, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({data_type: dataType, provider}),
  }));
}
