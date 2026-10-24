import {eraFor, istNow} from '../../dashboard/schedule';
import {parseSessionDays} from '../../dashboard/server-config';
import {sectionValue, topValue} from '@/lib/server/mia-config';

// T-392: the configuration the Market insight layout needs, from the SAME files the Python services read. Pure
// functions (no file access): lib/server/market-insight/context-service reads the files once through the one web config
// reader (lib/server/mia-config, T-1208) and calls these; the YAML readers are that module's, not copies.
//   stale limit     mia/config/market_context.yaml  stale_after_seconds   (the Orchestrator context card's limit: one
//                   limit for the band, every panel and the desk card, review must-fix 10)
//   wall / corridor mia/config/market_context.yaml  walls.near_wall_pct, buildup.atm_strikes_each_side
//   option floors   mia/config/risk.yaml            option_quality.*      (UNVALIDATED gate floors, shown as context)
//   session days    mia/config/session_days.json    days                  (T-1652: the server schedule reader's answer
//                   per day, mia/market_schedule.py; a served special session such as Muhurat is OPEN)
//   session times   the shell loader's schedule, date-selected era          (index frozen window, F&O close, expiry instant)
// A value that cannot be read is null and listed in `problems`; nothing falls back to a number written here.

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

export function parseMarketContext(text) {
  const live = topValue(text, 'live_sources');
  return {
    stale_after_seconds: num(topValue(text, 'stale_after_seconds')),
    live_sources: Array.isArray(live) ? live.map(String).filter(Boolean) : null,
    near_wall_pct: num(sectionValue(text, 'walls', 'near_wall_pct')),
    atm_strikes_each_side: num(sectionValue(text, 'buildup', 'atm_strikes_each_side')),
  };
}

/** The direct keys of risk.yaml option_quality (its nested nifty_weekly block is a separate, disabled set). */
export function parseOptionQuality(text) {
  return {
    max_bid_ask_spread_percent: num(sectionValue(text, 'option_quality', 'max_bid_ask_spread_percent')),
    min_option_volume: num(sectionValue(text, 'option_quality', 'min_option_volume')),
    min_option_oi: num(sectionValue(text, 'option_quality', 'min_option_oi')),
  };
}

/**
 * The route's answer: every value with the file it came from; missing values null and named in `problems`.
 * `files` are readConfigFiles texts (marketContext, risk); `base` is dashboardConfig over the same read (schedule, calendar).
 */
export function buildContextConfig(files, base) {
  const mc = parseMarketContext(files.marketContext);
  const oq = parseOptionQuality(files.risk);
  const sessionDays = parseSessionDays(files.sessionDays)?.days || null;
  const era = eraFor(base?.schedule, istNow(Date.now())?.date);
  const sch = {
    era: era?.id ?? null,
    index_frozen: era?.segments?.INDEX?.frozen ?? null,
    fo_continuous: era?.segments?.FO?.continuous ?? null,
    expiry_instant: era?.index_option_expiry_instant ?? null,
  };
  const problems = [];
  if (mc.stale_after_seconds === null) problems.push('stale_after_seconds not readable in market_context.yaml');
  if (!sessionDays) problems.push('session days not readable in session_days.json');
  if (!sch.index_frozen) problems.push('index frozen window not readable in session_schedule.yaml');
  if (oq.max_bid_ask_spread_percent === null) problems.push('option_quality not readable in risk.yaml');
  return {
    stale_after_seconds: mc.stale_after_seconds,
    stale_source: 'mia/config/market_context.yaml stale_after_seconds (shared with the Orchestrator market-context card)',
    live_sources: mc.live_sources,
    near_wall_pct: mc.near_wall_pct,
    atm_strikes_each_side: mc.atm_strikes_each_side,
    option_quality: { ...oq, source: 'mia/config/risk.yaml option_quality (UNVALIDATED)' },
    session_days: sessionDays,
    holiday_source: 'mia/config/session_days.json',
    schedule: { ...sch, source: 'mia/config/session_schedule.yaml' },
    problems,
  };
}
