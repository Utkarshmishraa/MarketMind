// T-392: the configuration the Market insight v2 layout needs, parsed from the SAME files the Python services read.
// Pure functions (no file access): app/api/market-insight/context/route.js reads the files and calls these.
//   stale limit     mia/config/market_context.yaml  stale_after_seconds   (the Orchestrator context card's limit: one
//                   limit for the band, every panel and the desk card, review must-fix 10)
//   wall / corridor mia/config/market_context.yaml  walls.near_wall_pct, buildup.atm_strikes_each_side
//   option floors   mia/config/risk.yaml            option_quality.*      (UNVALIDATED gate floors, shown as context)
//   holidays        mia/config/market_calendar.json holidays              (expiry holiday shift, trading days left)
//   session times   mia/config/session_schedule.yaml current era          (index frozen window, F&O close, expiry instant)
// A value that cannot be read is null and listed in `problems`; nothing falls back to a number written here.

export const CONFIG_FILES = {
  marketContext: 'market_context.yaml',
  risk: 'risk.yaml',
  calendar: 'market_calendar.json',
  schedule: 'session_schedule.yaml',
};

/** CRLF checkouts (Windows) read the same as LF ones. */
export const lf = text => String(text ?? '').replace(/\r\n?/g, '\n');

const num = (text, re) => {
  const m = re.exec(text || '');
  if (!m) return null;
  const v = Number(m[1]);
  return Number.isFinite(v) ? v : null;
};

/** The indented block under a top-level `key:` line (up to the next top-level key). */
export function yamlBlock(text, key) {
  const lines = String(text || '').split(/\r?\n/);
  const start = lines.findIndex(l => new RegExp(`^${key}:\\s*(#.*)?$`).test(l));
  if (start < 0) return '';
  const out = [];
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^\S/.test(lines[i]) && !/^#/.test(lines[i])) break;
    out.push(lines[i]);
  }
  return out.join('\n');
}

export function parseMarketContext(raw) {
  const text = lf(raw);
  const live = /^live_sources:\s*\[([^\]]*)\]/m.exec(text || '');
  return {
    stale_after_seconds: num(text, /^stale_after_seconds:\s*([\d.]+)/m),
    live_sources: live ? live[1].split(',').map(x => x.trim().replace(/^["']|["']$/g, '')).filter(Boolean) : null,
    near_wall_pct: num(yamlBlock(text, 'walls'), /^\s+near_wall_pct:\s*([\d.]+)/m),
    atm_strikes_each_side: num(yamlBlock(text, 'buildup'), /^\s+atm_strikes_each_side:\s*(\d+)/m),
  };
}

export function parseOptionQuality(raw) {
  const block = yamlBlock(lf(raw), 'option_quality');
  // Only the two-space keys of option_quality itself (nifty_weekly below is a nested, disabled block).
  return {
    max_bid_ask_spread_percent: num(block, /^ {2}max_bid_ask_spread_percent:\s*([\d.]+)/m),
    min_option_volume: num(block, /^ {2}min_option_volume:\s*([\d.]+)/m),
    min_option_oi: num(block, /^ {2}min_option_oi:\s*([\d.]+)/m),
  };
}

export function parseCalendar(text) {
  try {
    const d = JSON.parse(text);
    const holidays = Array.isArray(d.holidays) ? d.holidays.filter(h => /^\d{4}-\d{2}-\d{2}$/.test(h)) : null;
    return { holidays, holidays_year: d.year ?? null, holidays_verified_on: d.verified_on ?? null };
  } catch {
    return { holidays: null, holidays_year: null, holidays_verified_on: null };
  }
}

const pair = (block, seg, key) => {
  const segBlock = new RegExp(`^(\\s+)${seg}:\\s*\\n((?:\\1\\s+.*\\n?)+)`, 'm').exec(block);
  if (!segBlock) return null;
  const m = new RegExp(`^\\s+${key}:\\s*\\["(\\d\\d:\\d\\d)",\\s*"(\\d\\d:\\d\\d)"\\]`, 'm').exec(segBlock[2]);
  return m ? [m[1], m[2]] : null;
};

/** Times of the era in force (the one with valid_to: null): index frozen window, F&O continuous, expiry instant. */
export function parseSchedule(text) {
  const t = lf(text);
  const at = t.search(/^\s+valid_to:\s*null/m);
  if (at < 0) return { era: null, index_frozen: null, fo_continuous: null, expiry_instant: null };
  const head = t.slice(0, at);
  const ids = [...head.matchAll(/^\s+- id:\s*"([^"]+)"/gm)];
  const era = ids.length ? ids[ids.length - 1][1] : null;
  const rest = t.slice(at);
  const next = rest.slice(1).search(/^\s+- id:/m);
  const block = next < 0 ? rest : rest.slice(0, next + 1);
  const instant = /index_option_expiry_instant:\s*"(\d\d:\d\d)"/.exec(block);
  return { era, index_frozen: pair(block, 'INDEX', 'frozen'), fo_continuous: pair(block, 'FO', 'continuous'), expiry_instant: instant ? instant[1] : null };
}

/** The route's answer: every value with the file it came from; missing values null and named in `problems`. */
export function buildContextConfig(files) {
  const mc = parseMarketContext(files.marketContext);
  const oq = parseOptionQuality(files.risk);
  const cal = parseCalendar(files.calendar ?? '');
  const sch = parseSchedule(files.schedule);
  const problems = [];
  if (mc.stale_after_seconds === null) problems.push('stale_after_seconds not readable in market_context.yaml');
  if (!cal.holidays) problems.push('holidays not readable in market_calendar.json');
  if (!sch.index_frozen) problems.push('index frozen window not readable in session_schedule.yaml');
  if (oq.max_bid_ask_spread_percent === null) problems.push('option_quality not readable in risk.yaml');
  return {
    stale_after_seconds: mc.stale_after_seconds,
    stale_source: 'mia/config/market_context.yaml stale_after_seconds (shared with the Orchestrator market-context card)',
    live_sources: mc.live_sources,
    near_wall_pct: mc.near_wall_pct,
    atm_strikes_each_side: mc.atm_strikes_each_side,
    option_quality: { ...oq, source: 'mia/config/risk.yaml option_quality (UNVALIDATED)' },
    holidays: cal.holidays, holidays_year: cal.holidays_year, holidays_verified_on: cal.holidays_verified_on,
    holiday_source: 'mia/config/market_calendar.json',
    schedule: { ...sch, source: 'mia/config/session_schedule.yaml' },
    problems,
  };
}
