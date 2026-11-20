// T-398: everything the chart draws, derived in one pure function from the payloads, the clock and the schedule, so
// the component only paints it and tests can check it without a canvas.
import { buildLevelLines, trendLines } from '@/lib/chart-history';
import { clampAge, sourceClockSkewTitle } from '@/lib/ist-format';
import { coarseDuration } from '@/lib/ui-core/age.js';
import { phaseAt, sessionTimes } from '@/lib/session-phase';
import { eraFor, hmText } from '@/lib/market-calendar';
import { behindToday } from '@/lib/market-day';
import { computeIndicators } from './indicators';
import { ageState, closedCandles, closedDayNote, closeKnownMinFor, closeMarks, INTERVAL_SECONDS, dataAsOf, emptyState, freezeWindow, freezeZones, indicatorRules, isIndexSymbol, isIntraday, istDate, legendLine, shownFrom, UNDERLYING_FROZEN_NOTE } from './model';
import { fillMarkers, fillsForTrade } from './trade-marks';
import { paneLevels } from './pairing';

const SPOT_CLOSED = new Set(['EARLY', 'PREOPEN', 'POSTAUCTION', 'CLOSED', 'HOLIDAY', 'WEEKEND']);
const FO_CLOSED = new Set(['EARLY', 'PREOPEN', 'CLOSED', 'HOLIDAY', 'WEEKEND']);

// T-1121 (owner 19 Oct: Charts tab grew to 14.9 GB, "application is lagging"): deriveChart runs on every tick and every
// second, and recomputed every indicator over the whole history each time (~250 MB churn per 30 s). Indicators depend
// only on the closed candles, so they are reused until a candle closes or the history changes.
let indicatorCache = { sig: '', value: null };
function cachedIndicators(closed, index, intraday) {
  const last = closed.at(-1);
  const sig = `${closed.length}|${closed[0]?.time}|${last?.time}|${last?.open}|${last?.high}|${last?.low}|${last?.close}|${last?.volume}|${index}|${intraday}`;
  if (indicatorCache.sig !== sig) indicatorCache = { sig, value: computeIndicators(closed, { index, intraday }) };
  return indicatorCache.value;
}

export function deriveChart({
  payload = null, timeframe = '5minute', nowSec, receivedSec = null, config = {}, view, journal = null, ideas = [], recordId = null,
  groupsOn = {}, visible = null, error = '', range = '',
}) {
  const schedule = config?.schedule || null;
  const raw = Array.isArray(payload?.candles) ? payload.candles : [];
  const phase = phaseAt(config || {}, nowSec * 1000);
  const today = istDate(nowSec);
  const times = phase.times || sessionTimes(eraFor(schedule, today));
  const weekly = timeframe === 'week';
  // T-1510: the same closed-candle rule as the other pane of a pair (model.closedCandles)
  const split = closedCandles(raw, timeframe, nowSec, { closeKnownMin: closeKnownMinFor(view.freezeKind, times), schedule, freezeKind: view.freezeKind });
  const closed = split.closed;
  const forming = split.forming;
  const intraday = isIntraday(timeframe);
  const zones = intraday ? freezeZones(forming ? [...closed, forming] : closed, schedule, view.freezeKind, nowSec) : [];
  const frozenNow = zones.some(z => nowSec >= z.start && nowSec < z.fullEnd);
  const indexSeries = Boolean(view.indexSeries || payload?.is_index);
  const indicators = cachedIndicators(closed, indexSeries, intraday);
  const rules = indicatorRules({ indexSeries, timeframe });

  const levelLines = buildLevelLines(payload?.levels, { candles: closed, visible })
    .filter(l => groupsOn[l.group]);
  const closeLines = groupsOn.prev === false ? [] : closeMarks(closed, zones, timeframe);
  // Owner 7 Nov: a trend line means something on the underlying, not on an option's premium, which also moves with time and IV
  const onPremium = Boolean(view.option && view.basis === 'premium');
  const trend = groupsOn.trend === false ? {lines: [], reason: '', notes: []}
    // T-3219: the pair's underlying pane above draws them (PairedChart / pane-data.paneDrawing); the words point there
    : onPremium ? {lines: [], reason: 'Drawn on the underlying chart above, not on the option premium.', notes: []}
    : trendLines(payload?.levels?.swings, closed, {currentTime: !weekly && forming ? Number(forming.time) : null, daily: !intraday});   // T-1029
  const fills = fillsForTrade(journal?.items, view.trade);
  const journalOk = journal?.status === 'AVAILABLE';
  // T-1510: idea and trade lines from the one pane rule (pairing.paneLevels), as on the other pane of a pair
  const own = paneLevels({ role: 'contract', symbol: view.ideasSymbol || view.chartSymbol || '', trade: view.trade, fills, journalOk, ideas, recordId });
  const ideaLines = own.lines.filter(l => l.group === 'idea');
  const mine = { lines: own.lines.filter(l => l.group === 'mine'), notes: own.notes };
  const markers = view.trade && groupsOn.mine !== false ? fillMarkers(fills, closed, view.trade, { priced: true }) : [];
  const mineLines = groupsOn.mine === false ? [] : mine.lines;

  let underlyingNote = '';
  if (view.option && view.basis === 'premium' && view.underlying) {
    const w = freezeWindow(schedule, today, isIndexSymbol(view.underlying) ? 'index' : 'cas');
    const nowMin = (nowSec - Math.floor(Date.parse(`${today}T00:00:00+05:30`) / 1000)) / 60;
    if (w && nowMin >= w[0] && nowMin < w[1] && phase.status === 'OPEN') underlyingNote = UNDERLYING_FROZEN_NOTE(hmText(w[0]), hmText(w[1]));
  }

  const asOf = dataAsOf(payload, receivedSec ?? nowSec, timeframe);
  const marketShut = (view.freezeKind ? SPOT_CLOSED : FO_CLOSED).has(phase.id);
  const age = ageState(asOf, nowSec, config?.staleSeconds, { frozen: frozenNow && Boolean(view.freezeKind), closed: marketShut });
  const lastBar = forming || closed[closed.length - 1] || null;
  const from = shownFrom(range, raw, payload?.range_start ?? null);   // T-3886: what the range shows; earlier bars are context

  return {
    phase, times, closed, forming, formingEnd: split.formingEnd, zones, frozenNow, indexSeries, indicators, rules, weekly, intraday,
    trend,
    lines: [...levelLines, ...ideaLines, ...closeLines, ...mineLines], mineNotes: mine.notes, fills, markers,
    underlyingNote, age, asOf, marketShut, lastPrice: lastBar ? lastBar.close : null,
    shownFrom: from, legend: legendLine({ closed, forming, formingEnd: split.formingEnd, timeframe, weekly, shownFrom: from, schedule, freezeKind: view.freezeKind }), schedule,
    empty: emptyState({ error, count: raw.length, phase, symbol: view.title || view.chartSymbol }),
    closedNote: raw.length ? closedDayNote(phase) : '', behind: weekly ? '' : behindToday(lastBar, phase, INTERVAL_SECONDS[timeframe] || null),   // T-4025
  };
}

/**
 * T-1928 (live 28-29 Oct: Charts "takes 60 s to finish", a 50-85 ms long task every second while nothing changed): the
 * parts of the chart that follow the wall clock and the live tick, laid over deriveChart's answer. deriveChart (levels,
 * trend lines, freeze zones, the closed-candle split; ~25 ms on 200 candles) runs on the data and the minute clock only;
 * this cheap step gives the last-price age at `nowSec`, the retry countdown, the loading line and the live tick's price.
 * `staleAt` is the second a LIVE price turns STALE (the page re-reads the clock then, so no age waits for the minute).
 */
export function chartNow(derived, { nowSec, config = {}, view = {}, liveTick = null, symbol = '', exchange = '', error = '', retryAt = null, loaded = true }) {
  const out = { ...derived };
  if (Number.isFinite(nowSec) && derived.asOf !== undefined) {
    out.age = ageState(derived.asOf, nowSec, config?.staleSeconds, { frozen: derived.frozenNow && Boolean(view?.freezeKind), closed: derived.marketShut });
  }
  if (error) out.empty = emptyState({ error, retrySeconds: retryAt === null ? null : Math.max(0, Math.ceil(retryAt / 1000 - nowSec)) });
  // T-844 / T-1648: until this chart's history arrives, say so (never "No candles in this window")
  else if (!loaded) out.empty = { kind: 'loading', reconnect: false, text: 'Loading candle history from Kite… (the live candle shows until it arrives)' };
  const snapshotStale = out.age?.tone === 'LIVE' && Number.isFinite(out.age.secs) && Number.isFinite(config?.staleSeconds)
    ? nowSec - out.age.secs + config.staleSeconds : null;
  if (!liveTick || liveTick.symbol !== symbol || liveTick.exchange !== (exchange || 'NSE')) {
    return out.age?.tone === 'LIVE' ? { ...out, staleAt: snapshotStale, age: { ...out.age, tone: 'DELAYED',
      text: `${out.age.text.replace(/^LIVE/, 'SNAPSHOT')} · waiting for ticks` } } : { ...out, staleAt: snapshotStale };
  }
  // T-1051: a closed or frozen market keeps the derived CLOSED / FROZEN state; only the last price is taken from the tick.
  // T-3813 (17 Nov 2026, before the open: 25,220.05, the stream's last tick of 16 Nov at 15:20, beside the header's close
  // 25,291.10): with the market closed the last candle's close (which carries the session's close) wins over a tick
  if (out.age?.tone === 'CLOSED' && Number.isFinite(derived.lastPrice)) return { ...out, staleAt: null };
  if (out.age?.tone === 'CLOSED' || out.age?.tone === 'FROZEN') return { ...out, staleAt: null, lastPrice: liveTick.ltp };
  const limit = config?.staleSeconds || 120;
  const priceAge = clampAge(nowSec - liveTick.received);
  const tone = liveTick.connected && priceAge < limit ? 'LIVE' : 'STALE';
  // T-1445 / T-1510: no ticking seconds on the pill; a fresh price says LIVE, a stale one its age in whole minutes
  const words = tone === 'LIVE' ? 'LIVE · Kite WebSocket' : `STALE · Kite WebSocket · ${coarseDuration(priceAge)}`;
  return { ...out, lastPrice: liveTick.ltp, staleAt: tone === 'LIVE' ? liveTick.received + limit : null, age: { tone, text: words, secs: priceAge,
    title: [`${priceAge} s since the last tick`, sourceClockSkewTitle(nowSec - liveTick.at)].filter(Boolean).join(' · ') } };
}
