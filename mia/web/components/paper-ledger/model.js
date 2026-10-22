export const simulationLabel = kind => kind === 'REPLAY' ? 'REPLAY / SIMULATED' : 'PAPER / SIMULATED';

const reported = value => value == null || value === '' ? 'Not reported by the ideas endpoint' : String(value);
const priceText = value => typeof value === 'number' && Number.isFinite(value) ? value.toFixed(2) : reported(value);

/** Recorded rule ideas from the existing /ideas read; no outcome, score or execution is inferred here. */
export function paperIdeaRows(data, istStamp = () => 'time unavailable', {segment = null, shorts = false, history = false, profiles = {}} = {}) {
  const items = Array.isArray(data?.items) ? data.items : [];
  return items.filter(idea => {
    const type = idea.segment || (idea.kind === 'OPTION' ? 'FNO' : 'STOCK');
    const triggered = (idea.events || []).some(event => event.type === 'ACTIVATED' || event.type === 'NEW_IDEA');
    const closed = triggered && idea.status !== 'ACTIVE';
    const shortStock = type !== 'FNO' && String(idea.side || '').toUpperCase() === 'SELL';
    return (!segment || type === segment) && (shorts || !shortStock) && (history || !closed);
  }).map((idea, index) => {
    const lastEvent = Array.isArray(idea.events) ? idea.events.at(-1) : null;
    const at = idea.triggered_at || lastEvent?.at || idea.created_at;
    const profile = profiles[String(idea.symbol || '').toUpperCase()];
    return {
      key: String(idea.idea_id ?? idea.id ?? index),
      time: at ? istStamp(at) || 'time unavailable' : 'Time not reported by the ideas endpoint',
      instrument: idea.contract?.tradingsymbol || idea.symbol || 'Instrument not reported by the ideas endpoint',
      side: reported(idea.side || (idea.kind === 'OPTION' ? 'BUY' : null)),
      state: reported(idea.status),
      family: reported(idea.family),
      ...(segment ? {stockContext: segment === 'STOCK' ? `${profile?.industry || 'Sector not reported'} · ${profile?.cap_bucket || 'Market-cap bucket not reported'}` : 'Only shown for stock ideas'} : {}),
      entry: priceText(idea.entry),
      stop: priceText(idea.stop),
      target: priceText(idea.targets?.[0]),
    };
  });
}

export function paperApproachingRows(data, istStamp = () => 'time unavailable') {
  return ['buy', 'sell'].flatMap(side => (data?.stocks?.[side] || []).filter(row => row.status === 'APPROACHING').map((row, index) => ({
    key: `${side}:${row.symbol || index}`,
    symbol: row.symbol || 'Symbol not supplied by daily scan',
    side: row.side || side.toUpperCase(),
    status: row.status,
    scanned: row.as_of ? istStamp(row.as_of) || 'time unavailable' : 'Scan time not reported',
    level: row.trigger ?? row.level ?? row.entry ?? 'Level not reported',
    reasons: Array.isArray(row.reasons) ? row.reasons.slice(0, 2).join(' · ') : 'Reason not reported',
  })));
}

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
    expectancy: Number.isFinite(mean) ? `${Number(mean).toFixed(2)} R after costs` : null};
}

function kindValue(kind) { return kind === 'REPLAY' ? 'REPLAY' : 'LIVE'; }

async function readJson(fetcher, url) {
  const response = await fetcher(url, {method: 'GET', cache: 'no-store'});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || data.reason || `Paper ledger HTTP ${response.status}`);
  return data;
}

export function fetchLedger(fetcher = fetch, kind = 'LIVE') {
  return readJson(fetcher, `/api/orchestrator/paper-ledger?kind=${kindValue(kind)}`);
}

export function fetchLedgerSession(fetcher = fetch, session, kind = 'LIVE') {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(session || ''))) throw new Error('Choose a valid session date');
  return readJson(fetcher, `/api/orchestrator/paper-ledger/sessions/${session}?kind=${kindValue(kind)}`);
}

export function cellTestId(cell, kind = 'LIVE') {
  const key = kind === 'REPLAY' ? cell.rule_version_id || cell.rule_version : cell.rule_version;
  return `ledger-cell-${String(cell.family || 'unknown').toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${String(key || 'unknown').toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
}
