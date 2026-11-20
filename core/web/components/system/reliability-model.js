// System › Health "Daily reliability", the trader's numbers of one session in plain
// words. Pure (unit-tested in tests/t2443-reliability-model.test.js). The numbers come from GET
// /api/ideas/operations/reliability (core/orchestrator/reliability_day.py), computed from what the stack already records; a
// measure the stack does not record says "not recorded yet" (or "not available here") with what would record it, never
// a guess. Watch only where a configured limit exists (the quote age limit, the API budgets, a labelled recorder gap);
// everything else is information.
import {istClock, istDateKey, istDateWeekday} from '@/lib/ist-format';
import {percentOf} from '@/lib/ui-core/money.js';
import {sizeFromMb} from '@/lib/ui-core/size';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** 'LIQUIDITY_WORSENED' -> 'liquidity worsened' (no internal code on screen). */
export const kindWords = kind => String(kind || 'alert').toLowerCase().replace(/_/g, ' ');
/** 2000 -> '2.0 s', 120 -> '0.12 s'. */
export const secs = ms => (num(ms) === null ? '?' : ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${(ms / 1000).toFixed(2)} s`);

/** The order and titles of the five measures. */
export const MEASURES = Object.freeze([
  ['freshness', 'Data age at decision time'],
  ['alerts', 'Alerts withdrawn or repeated'],
  ['capture', 'Minutes of the session recorded'],
  ['deploys', 'Deploys and hotfixes'],
  ['restart_latency', 'Reads just after a restart'],
  ['memory', 'Service memory'],
]);

const line = (id, level, text, todo = null, notes = []) => ({id, title: Object.fromEntries(MEASURES)[id], level, text, todo, notes});
const couldNot = (id, m) => line(id, 'watch', `Could not check: ${m.why || 'this number could not be read'}.`,
  'Reload the page in a minute; if it stays, open Every service.');

function freshness(m) {
  if (m.status !== 'measured') return line('freshness', 'info', 'Not recorded yet: no record of the cards and alerts is kept on this machine.');
  // the card's bar age when it was first shown (its trigger bar's close to the card record), information only
  const b = rec(m.bars);
  const bars = b.status === 'measured' && num(b.p50_s) !== null
    ? `Bar age at decision time: half the cards within ${secs(b.p50_s * 1000)} of their bar’s close, 95% within ${secs(b.p95_s * 1000)}, the oldest ${secs(b.max_s * 1000)} (${plural(b.cards - (b.no_bar_time || 0), 'card')}).`
    : b.status === 'measured' ? 'Bar age at decision time: no live card yet this session.'
      : 'Bar age at decision time: not recorded on this machine (no card record).';
  const limit = `${num(m.limit_seconds) ?? 60} s`;
  if (!m.moments) return line('freshness', 'info', 'No Ready card or quote-based alert yet this session.', null, [bars]);
  const worst = list(m.by_hour).filter(h => h.old).sort((a, b) => b.old / b.moments - a.old / a.moments)[0];
  const hourText = h => `${h.hour}:00–${String(Number(h.hour) + 1).padStart(2, '0')}:00`;
  const noTime = m.no_time ? ` ${m.no_time} had no quote time at all.` : '';
  const text = m.old
    ? `${m.old} of ${plural(m.moments, 'decision moment')} (${percentOf(m.old / m.moments)}) used a quote older than ${limit}.${noTime}`
    : `All ${plural(m.moments, 'decision moment')} used a quote within ${limit}.${noTime}`;
  const notes = [worst ? `Worst hour: ${hourText(worst)}, ${worst.old} of ${worst.moments} late.` : null,
    'Decision moments: each Ready card when first shown and each alert that rests on a live quote.', bars].filter(Boolean);
  return line('freshness', m.old ? 'watch' : 'info', text,
    m.old ? 'Open Services and data collection: late quotes usually mean market data was slow at that hour.' : null, notes);
}

function alerts(m) {
  if (m.status !== 'measured') return line('alerts', 'info', 'Not recorded yet: no alert log is kept on this machine.');
  if (!m.firings) return line('alerts', 'info', 'No alert fired this session.');
  const within = `${num(m.within_seconds) ?? 60} s`;
  const text = `${plural(m.firings, 'alert')} fired; ${m.withdrawn} withdrawn within ${within}; ${plural(m.repeat_firings, 'repeat firing')} of the same setup.`;
  // T-3809: why they were withdrawn, by kind and reason, when the service says it
  const reasons = list(m.withdrawn_by_reason).map(r => `${r.count} ${kindWords(r.kind)}: ${String(r.reason || '').toLowerCase().replace(/_/g, ' ')}`);
  const notes = [
    ...(reasons.length ? [`Why withdrawn: ${reasons.join('; ')}.`] : []),
    ...list(m.withdrawn_examples).slice(0, 3).map(w => `Withdrawn: ${w.symbol} (${kindWords(w.kind)}) after ${Math.round(w.seconds)} s.`),
    ...list(m.repeat_examples).slice(0, 3).map(r => `Repeated: ${r.symbol} ${kindWords(r.kind)} fired ${r.firings} times.`),
    'Your own dismissals and alerts replaced by a stronger one are not counted as withdrawn.'];
  return line('alerts', 'info', text, null, notes);
}

/** the collector's ticks and closed 1-minute bars per session minute, one plain line. */
function engineLine(e) {
  const run = q => `${q.from}${q.to !== q.from ? `–${q.to}` : ''}`;
  if (e.status === 'measured' && e.expected_minutes) {
    const quiet = list(e.quiet);
    return `Live ticks in ${e.tick_minutes} of ${e.expected_minutes} session minutes, closed bars in ${e.bar_minutes}.`
      + (quiet.length ? ` No tick: ${quiet.slice(0, 3).map(run).join(', ')}${e.quiet_runs > 3 ? ', …' : ''}.` : '');
  }
  // the collector rests off-market (the service decides it through shared.session): said plainly, not an error
  if (e.status === 'resting') return `Live ticks and bars per minute: ${e.why}.`;
  if (e.status === 'error') return `Live ticks and bars per minute: could not check (${e.why || 'the collector did not answer'}).`;
  if (e.status === 'not_kept') return 'Live ticks and bars per minute: not kept for this day (the collector kept no counts).';
  return 'Live ticks and bars per minute: not recorded here.';
}

function capture(m) {
  const engine = engineLine(rec(m.engine));
  if (m.status === 'error') return {...couldNot('capture', m), notes: [engine]};
  if (m.status === 'no_session') return line('capture', 'info', `No market session on this day (${m.why}).`, null, [engine]);
  if (m.status !== 'measured') return line('capture', 'info', 'Not recorded yet: market data does not report minutes per dataset (it needs the newer market-data build).', null, [engine]);
  const sets = list(m.datasets);
  if (!m.expected_minutes) return line('capture', 'info', 'The session has just opened: nothing to count yet.', null, [engine]);
  const worst = [...sets].sort((a, b) => (a.share ?? 1) - (b.share ?? 1))[0];
  const gaps = list(m.gaps);
  const gapText = gaps.length
    ? ` ${plural(m.gap_minutes, 'minute')} not recorded, labelled: ${gaps.slice(0, 3).map(g => `${g.from}${g.to !== g.from ? `–${g.to}` : ''} (${g.reason})`).join('; ')}${gaps.length > 3 ? '; …' : ''}.`
    : ' No labelled gap.';
  const text = worst
    ? `${sets.length === 1 ? worst.name : `Lowest: ${worst.name}`}, ${worst.minutes} of ${m.expected_minutes} session minutes (${percentOf(worst.share ?? 0)}).${gapText}`
    : `Nothing recorded yet of ${m.expected_minutes} session minutes.${gapText}`;
  const notes = [...sets.map(d => `${d.name}: ${d.minutes} of ${d.expected} (${percentOf(d.share ?? 0)}).`), engine];
  return line('capture', gaps.length || !worst ? 'watch' : 'info', text,
    gaps.length || !worst ? 'Open Services and data collection; charts show these minutes as not recorded, never filled in.' : null, notes);
}

function deploys(m) {
  if (m.status === 'error') return couldNot('deploys', m);
  if (m.status === 'measured') {
    // T-3809: the deploy record (copied by the host watchdog) tells a deploy from an unplanned restart
    const restarts = num(m.stack_restarts) ?? 0, planned = num(m.stack_deploys) ?? 0, unplanned = num(m.unplanned_stack_restarts);
    const hotfixes = Object.entries(rec(m.service_deploys)).map(([s, n]) => `${s} ${n}`);
    const text = `${plural(restarts, 'whole-app restart')} this day: ${plural(planned, 'deploy')}${num(m.rollbacks) ? ` (${m.rollbacks} a rollback)` : ''}`
      + `${unplanned ? `, ${unplanned} not from a deploy` : ', none unplanned'}.`;
    return line('deploys', unplanned ? 'watch' : 'info', text,
      unplanned ? 'Open Logs for the restart times; a restart without a deploy is a crash, Docker or the PC.' : null,
      [hotfixes.length ? `One-service deploys: ${hotfixes.join(', ')}.` : 'No one-service deploy this day.']);
  }
  const seen = [];
  if (num(m.stack_restarts) !== null) {
    seen.push(m.stack_restarts
      ? `Seen here: the whole app restarted ${m.stack_restarts === 1 ? 'once' : `${m.stack_restarts} times`} this day (a deploy, a rollback or a Docker restart all look the same from inside).`
      : 'Seen here: the whole app did not restart this day.');
  }
  const last = rec(m.last_deploy);
  if (last.at) seen.push(`The last deploy finished ${istDateWeekday(last.at)} at ${istClock(last.at)}.`);
  return line('deploys', 'info',
    'Not available here: deploys, rollbacks, hotfixes and minutes off the last good build are recorded on the PC, where no service can read them.',
    null, [...seen, 'Copying that record into the folder the services already read would show it here.']);
}

function restartLatency(m) {
  if (m.status === 'error') return couldNot('restart_latency', m);
  if (!m.restarts) return line('restart_latency', 'info', 'No service restarted this day.');
  const services = list(m.services);
  const slow = services.filter(s => s.over_budget);
  const about = s => {
    const a = rec(s.after), st = rec(s.steady);
    if (!a.reads) return `${s.service}: no read in the ${Math.round((num(m.after_seconds) ?? 300) / 60)} minutes after its restart.`;
    return `${s.service}: 95% of reads within ${secs(a.p95_ms)} just after a restart (${plural(a.reads, 'read')}, the first ${secs(a.first_ms)})`
      + `${st.reads ? ` vs ${secs(st.p95_ms)} the rest of the day` : ''}${num(s.budget_ms) !== null ? `; limit ${secs(s.budget_ms)}` : ''}.`;
  };
  // T-3809: restarts from a deploy apart from unplanned ones, when the deploy record could be read
  const split = num(m.unplanned) !== null ? ` ${m.unplanned ? `${plural(m.unplanned, 'restart')} not from a deploy (${services.filter(s => s.unplanned).map(s => `${s.service} ${s.unplanned}`).join(', ')})` : 'All from deploys'}.` : '';
  const text = `${plural(m.restarts, 'restart')} this day.${split} ${slow.length ? `Slow after a restart: ${slow.map(s => s.service).join(', ')}.` : 'Reads after a restart stayed within their limits.'}`;
  return line('restart_latency', slow.length ? 'watch' : 'info', text,
    slow.length ? 'Nothing to do now; first reads after a restart are slow until the service warms its answers.' : null, services.map(about));
}


/**
 * one plain line per service from the memory measure (the host watchdog's hourly samples), for the service
 * cards: {service: {text, value (the card face's few words: '580 MB / 4 GB · +180 MB'), level, sentence (the drawer)}}. "Memory 463 MB of 4 GB, +31 MB since 09:15"; watch when the read judged it
 * (above its UNCALIBRATED share of the limit or growing faster than its limit per hour).
 */
// T-3809 (System page 17 Nov 08:45: jobs "5 GB / 12 GB", the previous evening's last sample under its night limit,
// read as now while it ran at its 4.5 GB session limit): a sample older than this says its time on the face
const MEMORY_SAMPLE_OLD_MS = 2 * 3600 * 1000;
export function memoryLines(body, now = Date.parse(rec(body).computed_at || '') || Date.now()) {
  const m = rec(list(rec(body).measures).find(x => x?.id === 'memory'));
  if (m.status !== 'measured') return {};
  const day = rec(body).day;
  const sampled = s => {
    const at = Date.parse(s.at || '');
    if (!Number.isFinite(at) || now - at <= MEMORY_SAMPLE_OLD_MS) return '';
    return ` (not sampled since ${istDateKey(s.at) !== istDateKey(new Date(now).toISOString()) ? `${istDateWeekday(s.at)} ` : ''}${istClock(s.at)})`;
  };
  return Object.fromEntries(list(m.services).map(s => {
    const since = s.since_at ? `${istClock(s.since_at)}${day && istDateKey(s.since_at) !== day ? ` ${istDateWeekday(s.since_at)}` : ''}` : null;
    // UI refinement S9: a growth that rounds to nothing ("+0 B") is not said
    const grown = since && num(s.since_start_mb) !== null && Math.abs(num(s.since_start_mb)) >= 0.5;
    const text = `Memory ${sizeFromMb(s.now_mb)} of ${sizeFromMb(s.limit_mb)}${grown ? `, ${sizeFromMb(s.since_start_mb, {sign: true})} since ${since}` : ''}`;
    const value = `${sizeFromMb(s.now_mb)} / ${sizeFromMb(s.limit_mb)}${grown ? ` · ${sizeFromMb(s.since_start_mb, {sign: true})}` : ''}${sampled(s)}`;
    const why = list(s.why).map(w => (w === 'growing' ? `growing ${sizeFromMb(s.per_hour_mb)} an hour since it warmed up`
      : `above ${num(rec(m.limits).warn_pct) ?? '?'}% of its limit`));
    const sentence = [text, `The day’s high ${sizeFromMb(s.high_mb)}, ${sizeFromMb(s.day_start_mb)} at ${istClock(s.day_start_at)} (first sample of the day)`,
      num(s.per_hour_mb) !== null ? `${sizeFromMb(s.per_hour_mb, {sign: true})} an hour since it warmed up` : null,
      why.length ? `Watch: ${why.join(' and ')}` : null].filter(Boolean).join('. ') + '.';
    return [s.service, {text, value, level: s.level === 'watch' ? 'watch' : 'info', sentence,
      // a start time is said only from a recent sample (an old one may predate a restart since)
      started: sampled(s) ? null : s.started_at || null}];
  }));
}

function memoryMeasure(m) {
  if (m.status === 'error') return couldNot('memory', m);
  if (m.status !== 'measured') return line('memory', 'info', 'Not recorded yet: the watchdog samples each service’s memory every hour while the app runs.');
  const lines = memoryLines({measures: [m]});
  const services = list(m.services);
  const watch = services.filter(s => s.level === 'watch').map(s => s.service);
  const lim = rec(m.limits);
  const notes = [...services.map(s => `${s.service}: ${lines[s.service].sentence}`),
    num(lim.warn_pct) !== null
      ? `Watch above ${lim.warn_pct}% of a service’s limit or growing more than ${sizeFromMb(lim.growth_mb_per_hour)} an hour (first values, not yet calibrated).`
      : 'The watchdog has not reported its warning limits, so nothing is judged.'];
  return line('memory', watch.length ? 'watch' : 'info',
    watch.length ? `Memory to watch: ${watch.join(', ')}.` : `${plural(services.length, 'service')} within their memory limits.`,
    watch.length ? 'Nothing to do now; a service that keeps growing through the session is a leak to report.' : null, notes);
}

const BUILD = {freshness, alerts, capture, deploys, restart_latency: restartLatency, memory: memoryMeasure};

/**
 * the one number of each measure for the card's compact tile: value (short),
 * a small label, and the line's level (watch colour). '—' with a "not recorded" label where the stack records nothing;
 * the sentences stay in the drawer (the card's lines).
 */
const TILE_LABEL = Object.freeze({freshness: 'decisions made on old quotes', alerts: 'alerts withdrawn after sending', capture: 'session recorded',
  deploys: 'app restarts that day', restart_latency: 'service restarts that day', memory: 'services to watch for memory'});
function tileOf(id, m, level) {
  const t = (value, label = TILE_LABEL[id]) => ({id, value, label, level, title: Object.fromEntries(MEASURES)[id]});
  if (!m) return t('—', 'not recorded');
  if (m.status === 'error') return t('—', 'could not check');
  if (id === 'freshness') return m.status === 'measured' && m.moments ? t(`${m.old} of ${m.moments}`) : t('—', m.status === 'measured' ? 'no decision yet' : 'not recorded');
  if (id === 'alerts') return m.status === 'measured' ? (m.firings ? t(`${m.withdrawn} of ${m.firings}`) : t('0', 'alerts fired')) : t('—', 'not recorded');
  if (id === 'capture') {
    if (m.status === 'no_session') return t('—', 'no session');
    if (m.status !== 'measured' || !m.expected_minutes) return t('—', 'not recorded');
    const shares = list(m.datasets).map(d => d.share ?? 0);
    return t(shares.length ? percentOf(Math.min(...shares)) : '0%');
  }
  if (id === 'memory') return m.status === 'measured' ? t(String(list(m.services).filter(s => s.level === 'watch').length)) : t('—', 'memory not recorded');
  if (id === 'deploys') {
    if (num(m.stack_restarts) === null) return t('—', 'not available');
    // T-3809: '9 app restarts · all deploys' / '· 1 unplanned'
    const u = num(m.unplanned_stack_restarts);
    return t(String(m.stack_restarts), u === null ? TILE_LABEL[id] : `${TILE_LABEL[id]} · ${u ? `${u} unplanned` : 'all deploys'}`);
  }
  const slow = list(m.services).filter(s => s.over_budget).length;
  const unplanned = num(m.unplanned);
  // '18 service restarts · 3 slow just after'; T-3809: '· all deploys' / '· 2 unplanned'
  const parts = [TILE_LABEL[id], unplanned === null ? null : unplanned ? `${unplanned} unplanned` : 'all deploys', slow ? `${slow} slow just after` : null];
  return t(String(num(m.restarts) ?? 0), parts.filter(Boolean).join(' · '));
}

/**
 * The card: {level, word, headline, lines[], tiles[]}. ``body`` is the read (undefined while reading), ``failed`` its error.
 */
export function reliabilityCard(body, {failed = false} = {}) {
  if (!body) {
    return failed
      ? {level: 'watch', word: 'Could not check', headline: 'Could not check: the daily numbers did not answer. Reload the page in a minute.', lines: [], tiles: []}
      : {level: 'info', word: 'Reading', headline: 'Reading today’s numbers…', lines: [], tiles: []};
  }
  const byId = Object.fromEntries(list(body.measures).map(m => [m?.id, rec(m)]));
  const lines = MEASURES.map(([id]) => (byId[id] ? BUILD[id](byId[id]) : line(id, 'info', 'Not recorded yet.')));
  const watch = lines.filter(l => l.level === 'watch');
  const day = body.day ? istDateWeekday(`${body.day}T12:00:00+05:30`) : 'this session';
  const headline = watch.length
    ? `${day}: ${plural(watch.length, 'number')} to watch (${watch.map(l => l.title.toLowerCase()).join(', ')}).`
    : `${day}: no number needs a look.`;
  const tiles = lines.map(l => tileOf(l.id, byId[l.id], l.level));
  return {level: watch.length ? 'watch' : 'info', word: watch.length ? 'Watch' : 'Fine', headline, day, lines, tiles};
}
