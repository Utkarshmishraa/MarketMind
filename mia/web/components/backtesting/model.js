// T-1227: the Backtest page's mapper. It turns GET /api/orchestrator/backtest/families, GET/POST
// /api/orchestrator/replay/alert-check, the saved daily-engine runs (/api/backtest/runs) and the user strategies' night
// runs into the words and formatted numbers the page shows. Formatting only: every figure, verdict and state arrives
// from the server; unknown stays "unknown" (never 0). Replay / research figures only; nothing here approves a trade.

// ── nightly results per idea family (T-1021, T-1056, T-1063) ─────────────────────────────────────────────────────────
const FAMILY_NAMES = {
  STAGED_BREAKOUT: 'Staged breakout', STAGED_BREAKDOWN: 'Staged breakdown',
  INTRADAY_BREAKOUT: 'Intraday breakout', INTRADAY_BREAKDOWN: 'Intraday breakdown',
};
export const familyName = f => FAMILY_NAMES[f] || String(f || '').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
export const rupees = v => (v == null ? 'unknown' : `${v < 0 ? '−' : '+'}₹${Math.abs(Math.round(v)).toLocaleString('en-IN')}`);
export const pct = v => (v == null ? 'unknown' : `${Math.round(v * 100)}%`);
const tone = v => (v == null ? '' : v < 0 ? 'loss' : 'gain');
const VERDICT = {CERTIFIED: 'Certified', REJECTED: 'Failed holdout', NOT_CERTIFIED: 'Unproven'};
const RESULT = {T1_BEFORE_STOP: 'Target 1 before stop', STOP_FIRST: 'Stop first', NEITHER: 'Neither by the time limit'};
const INDEX = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
const when = iso => {
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? 'unknown' : t.toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false});
};

/** T-1055 / T-1062: where an alert's moment opens. An index option: Insight Price vs OI on that day and strike with the
 * alert minute pinned. Anything else: the Charts page scrolled to the moment; the idea's levels are drawn only when they
 * are prices of that chart (a stock idea), never an option's premium on the underlying's chart. */
export function chartLink(idea, at, what) {
  const t = Date.parse(at || '');
  const option = Boolean(idea?.contract || idea?.strike);
  if (option && INDEX.has(idea?.symbol) && idea?.strike != null && Number.isFinite(t)) {
    const ist = new Date(t + 19800000).toISOString();
    const q = new URLSearchParams({view: 'pvo', index: idea.symbol, date: ist.slice(0, 10), strike: `${Number(idea.strike)}${idea.option_type || ''}`, at: ist.slice(11, 16)});
    return `/market-insight?${q.toString()}`;
  }
  const q = new URLSearchParams({symbol: idea?.symbol || '', kind: INDEX.has(idea?.symbol) ? 'index' : 'stock', at: at || '', replay: what || 'alert'});
  if (!option) for (const [k, v] of [['entry', idea?.entry], ['stop', idea?.stop], ['t1', idea?.targets?.[0]], ['t2', idea?.targets?.[1]]]) if (v != null) q.set(k, String(v));
  return `/chart?${q.toString()}`;
}

/** T-1056: a family's newest example wins and stops, newest first, each linked to the chart at its entry. */
export function exampleRows(ex) {
  return [...(ex?.wins || []).map(t => ({...t, kind: 'win'})), ...(ex?.losses || []).map(t => ({...t, kind: 'loss'}))]
    .sort((a, b) => String(b.entry_at).localeCompare(String(a.entry_at)))
    .map(t => {
      const option = Boolean(t.contract && t.contract !== t.symbol);   // option premiums: levels are not drawn on the underlying's chart
      return {
        key: `${t.kind}-${t.rank}-${t.entry_at}`, kind: t.kind, entry: when(t.entry_at), symbol: t.symbol, traded: t.contract || t.symbol,
        levels: `${[t.entry, t.stop, t.t1].map(v => (v == null ? '—' : Number(v).toFixed(2))).join(' · ')}${option ? ' (premium)' : ''}`,
        result: `${RESULT[t.outcome] || t.outcome}${t.exit_reason ? ` · ${String(t.exit_reason).toLowerCase().replace(/_/g, ' ')}` : ''}`,
        resultTone: t.kind === 'loss' ? 'loss' : 'gain', net: rupees(t.net_rupees), netTone: t.net_rupees < 0 ? 'loss' : 'gain',
        chart: chartLink(option ? {symbol: t.symbol, contract: t.contract, strike: t.strike, option_type: /(CE|PE)$/.exec(String(t.contract))?.[1] || ''}
          : {symbol: t.symbol, entry: t.entry, stop: t.stop, targets: [t.t1]}, t.entry_at, 'backtest trade'),
      };
    });
}

/** The nightly results card: state notes, the run stamp and one row per family and side. */
export function familiesView(data, istStamp) {
  if (!data) return null;
  const stale = data.freshness?.stale !== false;
  const families = Array.isArray(data.families) ? data.families : [];
  return {
    runStamp: data.run?.finished_at ? {text: `${stale ? 'Not current · ' : ''}run ${istStamp(data.run.finished_at)}`, stale, title: data.freshness?.message || undefined} : null,
    unavailable: data.state === 'UNAVAILABLE' ? `Backtest results unavailable: ${data.reason}` : null,
    empty: data.state === 'EMPTY',
    older: data.state === 'OLDER_VERSION' ? String(data.older_note || '') : null,
    basis: data.basis || null,
    rows: families.map(r => {
      const examples = (r.examples?.wins?.length || 0) + (r.examples?.losses?.length || 0);
      return {
        key: `${r.family}-${r.side}`, family: r.family, name: familyName(r.family), side: r.side,
        trades: Number(r.trades || 0).toLocaleString('en-IN'), net: rupees(r.expectancy_rs), netTone: tone(r.expectancy_rs),
        t1: pct(r.t1_rate), certification: r.certification, verdict: VERDICT[r.certification] || r.certification,
        sessions: r.from_session && r.to_session ? `${r.from_session.slice(0, 4)}–${r.to_session.slice(0, 4)}` : 'unknown',
        examplesLabel: examples ? `${r.examples.wins.length} wins · ${r.examples.losses.length} stops` : 'Examples',
        examples: exampleRows(r.examples),
      };
    }),
  };
}

// ── replay a recorded day (T-1049, T-1054) ───────────────────────────────────────────────────────────────────────────
const REPLAY_VERDICT = {
  MATCH: 'Matches the rules', 'SUPPRESSED-AS-EXPECTED': 'Held back, as the rules say', 'NO-ALERT-AS-EXPECTED': 'No alert, as the rules say',
  MISSING: 'Missing alert', UNEXPECTED: 'Alert the rules do not expect', MISMATCH: 'Different tier, expiry or state',
};
const DECISION = {
  FIRED: 'Alert', REFIRED: 'Alert again', ESCALATED: 'Alert, raised higher', REFRESHED: 'Updated, no new alert',
  SUPPRESSED: 'Held back (cooldown)', WITHDRAWN_THIN: 'Watch only (thin market)', NOT_ALERT: 'No alert',
};
const BAD = new Set(['MISSING', 'UNEXPECTED', 'MISMATCH']);
const OUTCOME = {
  TARGET_HIT: 'Target hit', TARGET_1_HIT: 'Target 1 hit', TARGET_2_HIT: 'Target 2 hit', TARGET_3_HIT: 'Target 3 hit', STOP_HIT: 'Stop hit',
  TRAILING_STOP_HIT: 'Trailing stop hit', TIME_EXIT: 'Time exit', EXPIRY_EXIT: 'Expiry exit', PLAN_EXIT: 'Plan exit', CONVERTED: 'Converted',
  IDEA_EXPIRED: 'Expired', IDEA_CANCELLED: 'Cancelled', IDEA_WITHDRAWN: 'Withdrawn', UNDERLYING_INVALIDATION: 'Invalidated',
  OPEN_AT_END: 'Still open when the day ended (result unknown)',
};
const decision = (d, tier) => `${DECISION[d] || d || 'unknown'}${tier && d !== 'NOT_ALERT' ? ` · ${tier}` : ''}`;
export const clock = t => (String(t || '').match(/\d{2}:\d{2}/) || ['unknown'])[0];
export const dayName = d => {
  const at = new Date(`${d}T12:00:00+05:30`);
  return Number.isNaN(at.getTime()) ? d : at.toLocaleDateString('en-IN', {weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata'});
};
export const duration = s => (s == null ? null : s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
const outcomeTone = o => (/STOP/.test(o) ? 'loss' : /^TARGET/.test(o) ? 'gain' : '');
const istIso = t => { const m = String(t || '').match(/^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})(?::(\d{2}))?/); return m ? `${m[1]}T${m[2]}:${m[3] || '00'}+05:30` : null; };

/** The replay card: the days to pick, the running progress and the last result with its rows and ideas. */
export function replayView(state) {
  const days = Array.isArray(state?.days) ? state.days : [];
  const perDay = state?.seconds_per_day || 211;
  const running = state?.running || null;
  const last = state?.last || null;
  const ideas = Array.isArray(last?.idea_list) ? last.idea_list : [];
  const ideaFor = sym => ideas.find(i => i.symbol === sym) || {symbol: sym};
  const oc = last?.outcomes;
  return {
    label: state?.label || 'TEST / HISTORICAL REPLAY',
    minutesPerDay: Math.round(perDay / 60 * 2) / 2,
    days: days.map(d => ({value: d, label: dayName(d)})),
    firstDay: last?.sessions?.[0] || days[0] || '',
    freeze: Boolean(state?.freeze),
    error: state?.error ? `The replay of ${dayName(state.error.session)} failed: ${state.error.message}` : null,
    running: running ? {
      text: `Replaying ${dayName(running.session)} · ${duration(running.elapsed_s || 0)} of about ${duration(running.expected_s || perDay)}`,
      progress: Math.min(95, Math.round(100 * (running.elapsed_s || 0) / (running.expected_s || perDay))),
    } : null,
    last: last ? {
      result: last.result, pass: last.result === 'PASS',
      days: (last.sessions || []).map(dayName).join(', '),
      verdict: last.result === 'PASS' ? 'Every alert matches the rules' : `${last.failing} problem${last.failing === 1 ? '' : 's'} found`,
      summary: `${last.ideas ?? 'unknown'} ideas · the alert service raised ${last.raised} alert${last.raised === 1 ? '' : 's'}, the rules expected ${last.expected}`
        + ` · end-of-day states ${last.state_checks?.ok ?? 0}/${last.state_checks?.total ?? 0} right${last.elapsed_s != null ? ` · took ${duration(last.elapsed_s)}` : ''}`,
      quiet: last.quiet_rows ? `${last.quiet_rows} other alert-queue row${last.quiet_rows === 1 ? '' : 's'} correctly raised no alert.` : null,
      rows: (Array.isArray(last.rows) ? last.rows : []).map((r, i) => ({
        key: `${r.time}-${r.symbol}-${i}`, verdict: r.verdict, time: clock(r.time), symbol: r.symbol,
        event: String(r.event || '').toLowerCase().replace(/_/g, ' '), rule: r.rule || undefined,
        expected: decision(r.expected, r.expected_tier), raised: decision(r.raised, r.raised_tier),
        verdictText: REPLAY_VERDICT[r.verdict] || r.verdict, bad: BAD.has(r.verdict), differences: (r.differences || []).join('; ') || undefined,
        chart: chartLink(ideaFor(r.symbol), istIso(r.time), r.event), chartLabel: `Open the chart of ${r.symbol} at ${clock(r.time)}`,
      })),
      outcomes: oc ? `${oc.target} reached a target · ${oc.stopped} hit the stop · ${oc.open_at_end} still open when the day ended${oc.other ? ` · ${oc.other} other` : ''}` : null,
      ideas: ideas.map(i => ({
        key: i.idea_id, outcome: i.outcome, fired: clock(i.fired_at), symbol: i.symbol,
        idea: `${String(i.family || '').toLowerCase().replace(/_/g, ' ')} ${i.side ? `· ${i.side}` : ''}`,
        levels: [i.entry != null && `E ${i.entry}`, i.stop != null && `SL ${i.stop}`, i.targets?.[0] != null && `T1 ${i.targets[0]}`].filter(Boolean).join(' · ') || 'unknown',
        ended: `${OUTCOME[i.outcome] || i.outcome}${i.outcome_at ? ` ${clock(i.outcome_at)}` : ''}`, endedTone: outcomeTone(i.outcome),
        alerted: i.alerted ? 'yes' : i.held_out ? `no (${String(i.held_out).replace(/_/g, ' ')})` : 'no',
        chart: chartLink(i, i.fired_at_iso || istIso(i.fired_at), 'idea'), chartLabel: `Open the chart of ${i.symbol} when the idea fired`,
      })),
    } : null,
  };
}

/** TEST replay report, mapped without deriving totals absent from the report response. */
export function testReplayReportView(data) {
  if (!data) return null;
  const validation = data.validation || {};
  return {
    sessions: Array.isArray(data.sessions) ? data.sessions.join(', ') : 'Unavailable',
    symbols: data.symbols_with_data ?? 'Unavailable',
    ideasBySession: Object.entries(data.new_ideas_per_session || {}).map(([session, count]) => `${session}: ${count}`),
    outcomes: Object.entries(data.outcomes || {}).map(([outcome, count]) => `${outcome.toLowerCase().replace(/_/g, ' ')}: ${count}`),
    reference: Array.isArray(data.reference_comparison) ? data.reference_comparison.map(row => ({
      key: `${row.session || ''}-${row.symbol || ''}-${row.alert_id || ''}`,
      label: [row.session, row.symbol, row.alert_id].filter(Boolean).join(' · ') || 'Reference alert',
      result: row.reproduced ? 'Reproduced' : 'Not reproduced',
    })) : [],
    missed: Array.isArray(validation.missed_triggers) ? validation.missed_triggers : [],
    orderingProblems: Array.isArray(validation.point_in_time_and_ordering_problems) ? validation.point_in_time_and_ordering_problems : [],
    duplicates: Array.isArray(validation.duplicate_ideas) ? validation.duplicate_ideas : [],
  };
}

// ── the daily engine's runs (Research lab) ───────────────────────────────────────────────────────────────────────────
const present = value => (value == null ? 'Unavailable' : typeof value === 'object' ? JSON.stringify(value) : String(value));
const numeric = value => typeof value === 'number' && Number.isFinite(value);

/** Win rate, trades and profit factor of a run. The API's win_rate is a fraction; legacy winRate is a percent. */
export function runMetrics(run) {
  const metrics = run?.metrics || {};
  const winRate = numeric(metrics.win_rate) ? `${(metrics.win_rate * 100).toFixed(1)}%` : numeric(run?.winRate) ? `${run.winRate}%` : 'Unavailable';
  const trades = metrics.total_trades ?? (Array.isArray(run?.trades) ? run.trades.length : run?.trades ?? run?.count);
  const factor = metrics.profit_factor ?? run?.profitFactor;
  return [
    {key: 'win', label: 'Win rate', value: winRate},
    {key: 'trades', label: 'Trades', value: present(trades)},
    {key: 'factor', label: 'Profit factor', value: numeric(factor) ? factor.toFixed(2) : 'Unavailable'},
  ];
}

/** One saved run in the history list. */
export function savedRun(run, index, istStamp) {
  return {
    key: run.id ?? index, id: run.id, symbol: run.symbol || 'Symbol unavailable', strategy: run.strategyName || run.strategy || 'Strategy unavailable',
    span: `${run.startDate || 'Start unavailable'} → ${run.endDate || 'End unavailable'} · Saved ${istStamp(run.runTime) || 'time unavailable'}`,
    note: run.summary || run.note || null,
    metrics: run.metrics || run.winRate != null || run.trades != null || run.profitFactor != null ? runMetrics(run) : null,
  };
}

/** The saved-runs body ({runs} or {items}) as a list. */
export const runList = data => {
  const value = data?.runs ?? data?.items;
  return Array.isArray(value) ? value : [];
};

/** The result panel's heading line, span and metrics for a fresh or a saved run. */
export function resultView(result) {
  if (!result) return null;
  const {data, request} = result;
  return {
    title: result.title, symbol: data.symbol || request?.symbol || 'Symbol unavailable',
    span: request ? `${request.start_date} → ${request.end_date} · ${request.config.strategy_name}` : `${data.startDate || 'Start unavailable'} → ${data.endDate || 'End unavailable'}`,
    metrics: runMetrics(data), full: JSON.stringify(data, null, 2), settings: JSON.stringify(request || data.config || {}, null, 2),
  };
}

/** Checks the run form; returns the request or the problem in words (nothing is sent with a problem). */
export function runRequest({symbol, strategy, startDate, endDate, configText}) {
  let config;
  try { config = JSON.parse(configText); } catch (error) { return {error: error instanceof Error ? error.message : 'Check the run configuration'}; }
  if (!config || Array.isArray(config) || typeof config !== 'object') return {error: 'Configuration must be a JSON object.'};
  if (!String(symbol || '').trim() || !startDate || !endDate || startDate > endDate) return {error: 'Choose a symbol and a valid start/end date range.'};
  return {request: {symbol: symbol.trim().toUpperCase(), start_date: startDate, end_date: endDate, config: {...config, strategy_name: strategy.trim() || 'default'}}};
}

/** The knowledge publish line: publishing, or the server's counts once it finished. */
export function publishLine(response) {
  if (!response) return null;
  if (response.status === 'publishing') return 'Publishing to AIAD…';
  return `Publish: ${response.status || 'unknown'} · accepted ${present(response.published)} · rejected ${present(response.rejected)}${response.detail ? ` · ${response.detail}` : ''}. AIAD indexes them for search.`;
}

// ── My strategies (T-1245) ───────────────────────────────────────────────────────────────────────────────────────────
/** The newest night run per strategy (the server lists runs newest first) and whether the active limit is reached. */
export function strategyRuns(runs = []) {
  const out = {};
  for (const run of runs || []) if (!out[run.strategy_id]) out[run.strategy_id] = run;
  return out;
}
export const activeLimitReached = list => (list?.active ?? 0) >= (list?.max_active ?? 5);
