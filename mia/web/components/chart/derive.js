// T-398: everything the chart draws, derived in one pure function from the payloads, the clock and the schedule, so
// the component only paints it and tests can check it without a canvas.
import { buildLevelLines, trendLines } from '@/lib/chart-history';
import { phaseAt, sessionTimes, eraFor, hmText } from '@/components/dashboard/schedule';
import { computeIndicators } from './indicators';
import {
  ageState, closedCandles, closedDayNote, closeKnownMinFor, closeMarks, dataAsOf, emptyState, fillMarkers, fillsAsOf, fillsForTrade, freezeWindow, freezeZones,
  indicatorRules, isIndexSymbol, isIntraday, istDate, legendLine, UNDERLYING_FROZEN_NOTE,
} from './model';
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
  payload = null, timeframe = '5minute', nowSec, receivedSec = null, config = {}, view, journal = null, ideas = [],
  groupsOn = {}, visible = null, error = '',
}) {
  const schedule = config?.schedule || null;
  const raw = Array.isArray(payload?.candles) ? payload.candles : [];
  const phase = phaseAt(config || {}, nowSec * 1000);
  const today = istDate(nowSec);
  const times = phase.times || sessionTimes(eraFor(schedule, today));
  const weekly = timeframe === 'week';
  // T-1510: the same closed-candle rule as the other pane of a pair (model.closedCandles)
  const split = closedCandles(raw, timeframe, nowSec, { closeKnownMin: closeKnownMinFor(view.freezeKind, times) });
  const closed = split.closed;
  const forming = split.forming;
  const intraday = isIntraday(timeframe);
  const zones = intraday ? freezeZones(forming ? [...closed, forming] : closed, schedule, view.freezeKind, nowSec) : [];
  const frozenNow = zones.some(z => nowSec >= z.start && nowSec < z.fullEnd);
  const indexSeries = Boolean(view.indexSeries || payload?.is_index);
  const indicators = cachedIndicators(closed, indexSeries, intraday);
  const rules = indicatorRules({ indexSeries, timeframe });

  // Legacy groupsOn.idea represented the old Levels-card checkbox. Ideas now have their own toolbar menu toggle,
  // so derive them regardless of that retired preference; LiveChart's display filter is the single source of visibility.
  const levelLines = buildLevelLines(payload?.levels, { candles: closed, visible })
    .filter(l => groupsOn[l.group]);
  const closeLines = groupsOn.prev === false ? [] : closeMarks(closed, zones, timeframe);
  const trend = groupsOn.trend === false ? {lines: [], reason: ''} : trendLines(payload?.levels?.swings, closed, visible);   // T-1029
  const fills = fillsForTrade(journal?.items, view.trade);
  const journalOk = journal?.status === 'AVAILABLE';
  // T-1510: idea and trade lines from the one pane rule (pairing.paneLevels), as on the other pane of a pair
  const own = paneLevels({ role: 'contract', symbol: view.ideasSymbol || view.chartSymbol || '', trade: view.trade, fills, journalOk, ideas });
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

  return {
    phase, times, closed, forming, formingEnd: split.formingEnd, zones, frozenNow, indexSeries, indicators, rules, weekly, intraday,
    trend,
    lines: [...levelLines, ...ideaLines, ...closeLines, ...mineLines], mineNotes: mine.notes, fills, markers, fillsAsOf: fillsAsOf(journal),
    underlyingNote, age, lastPrice: lastBar ? lastBar.close : null,
    legend: legendLine({ closed, forming, formingEnd: split.formingEnd, timeframe, weekly }),
    empty: emptyState({ error, count: raw.length, phase, symbol: view.chartSymbol }),
    closedNote: raw.length ? closedDayNote(phase) : '',
  };
}
