import {ideasBaseUrl} from '../../lib/backend-transport';
import rFormat from '../../lib/r-format.js';

import {provenanceLabel} from '../../lib/ui-core/provenance.js';

// T-2642 Part 8: the score source's plain label from the one vocabulary (a LIVE ledger row is a live-data paper outcome)
export const simulationLabel = kind => provenanceLabel(kind === 'REPLAY' ? 'REPLAY' : 'LIVE', 'paper');

export function cellView(cell = {}) {
  const n = Number.isFinite(cell.n) ? cell.n : 0;
  const hits = Number.isFinite(cell.hits) ? cell.hits : 0;
  const sample = `${hits} of ${n} hits`;
  if (cell.status === 'INSUFFICIENT_SAMPLE') {
    return {sample, result: `Too few trades to judge (${n} of ${cell.min_n ?? 'the required minimum'})`, interval: null, expectancy: null};
  }

  const rate = Number.isFinite(cell.hit_rate) ? `${Math.round(cell.hit_rate * 100)}% hit rate` : 'Hit rate unavailable';
  const ci = Array.isArray(cell.hit_rate_ci) && cell.hit_rate_ci.length === 2
    ? {low: cell.hit_rate_ci[0], high: cell.hit_rate_ci[1],
      label: `${Math.round((cell.ci_level ?? 0.95) * 100)}% Wilson confidence interval: ${Math.round(cell.hit_rate_ci[0] * 100)}% to ${Math.round(cell.hit_rate_ci[1] * 100)}%`}
    : null;
  const mean = cell.expectancy_r?.mean;
  return {sample, result: rate, interval: ci,
    expectancy: Number.isFinite(mean) ? `${rFormat.rText(mean, {signed: false})} after costs` : null};   // T-2155
}

function kindValue(kind) { return kind === 'REPLAY' ? 'REPLAY' : 'LIVE'; }

// T-1757: every paper-ledger read goes through the decisions proxy prefix (/api/ideas), the one browser
// route to decisions; the bare same-origin /api/ideas rewrite is deleted.
async function readJson(fetcher, path) {
  const response = await fetcher(`${ideasBaseUrl()}${path}`, {method: 'GET', cache: 'no-store'});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || data.reason || `Paper ledger HTTP ${response.status}`);
  return data;
}

export function fetchLedger(fetcher = fetch, kind = 'LIVE') {
  return readJson(fetcher, `/api/ideas/paper-ledger?kind=${kindValue(kind)}`);
}

export function fetchPaperToday(fetcher = fetch) {
  return readJson(fetcher, '/api/ideas/paper-today');   // T-3068
}

/** Owner 19 Nov 2026: the stored paper ledger replayed on one capital (and the table of every scenario). */
export function fetchPaperCapital(fetcher = fetch, capital) {
  const n = Number(capital);
  if (!Number.isFinite(n) || n <= 0) throw new Error('Choose a capital');
  return readJson(fetcher, `/api/ideas/paper-capital?capital=${Math.round(n)}`);
}

export function fetchPaperScorecard(fetcher = fetch) {
  return readJson(fetcher, '/api/ideas/paper-scorecard');   // owner 12 Nov 2026: the lane's session scorecard
}

export function fetchLedgerSession(fetcher = fetch, session, kind = 'LIVE') {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(session || ''))) throw new Error('Choose a valid session date');
  return readJson(fetcher, `/api/ideas/paper-ledger/sessions/${session}?kind=${kindValue(kind)}`);
}

export function cellTestId(cell, kind = 'LIVE') {
  const key = kind === 'REPLAY' ? cell.rule_version_id || cell.rule_version : cell.rule_version;
  return `ledger-cell-${String(cell.family || 'unknown').toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${String(key || 'unknown').toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
}
