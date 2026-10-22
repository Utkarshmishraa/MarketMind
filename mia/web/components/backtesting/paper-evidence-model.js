import {cellView} from '../paper-ledger/model';

/** Display-only mapping for the paper ledger's server-computed LIVE and REPLAY cells. */
export function paperEvidenceView(data, formatTime) {
  if (!data) return null;
  const runs = Array.isArray(data.runs) ? data.runs : [];
  const latestRun = runs[runs.length - 1] || null;
  return {
    state: data.status === 'UNAVAILABLE' ? 'UNAVAILABLE' : 'AVAILABLE',
    reason: data.status === 'UNAVAILABLE' ? data.reason || 'The paper ledger returned no reason.' : '',
    asOf: latestRun?.built_at ? formatTime(latestRun.built_at) || 'time unavailable' : 'as-of time UNAVAILABLE',
    stale: data.freshness?.stale === true,
    liveRows: data.live_rows ?? null,
    minimumSample: data.min_n ?? null,
    rows: (Array.isArray(data.cells) ? data.cells : []).map((cell, index) => {
      const view = cellView(cell);
      return {
        key: `${cell.family || 'unknown'}-${cell.rule_version_id || cell.rule_version || 'unknown'}-${cell.gate_verdict || 'unknown'}-${cell.split || 'unknown'}-${index}`,
        family: cell.family || 'Unlabelled family',
        rule: cell.rule_version || 'not recorded',
        gate: cell.gate_verdict || 'not recorded',
        split: cell.split || 'not recorded',
        sample: view.sample,
        result: view.result,
        expectancy: view.expectancy || 'UNAVAILABLE: insufficient sample or no expectancy returned',
      };
    }),
  };
}
