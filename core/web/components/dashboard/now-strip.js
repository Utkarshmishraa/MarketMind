// T-3759 (roadmap Phase 2, design local-data/reviews/2026-11-17-product-vision-awareness.md V-05): the Now strip of Home,
// first slice. One card whose rows follow the session phase, each row one question a trader asks at that hour and its
// answer in one line. Pure: it is built only from reads the page already holds (the GIFT NIFTY estimate, the gap, the
// market trend and what it rests on, the day's events, the index quote); it adds no read, no engine and no trading rule.
// Off-market it shows the last session's figures, said so. The phase comes from lib/session-phase (the served schedule),
// never from a clock rule here. Display only: nothing here approves or suggests a trade. Not yet built (they need an
// engine that does not exist: day-type call, carry check, the day against the plan): those rows are left out, never faked.
import {fromOpen} from '@/lib/market-day';
import {moveText} from '@/lib/ui-core/money.js';
import {giftLine} from './PhaseCard';

/** The minutes after the continuous open that count as "the open", and as "the first hour" (UNCALIBRATED display bounds). */
export const OPEN_WINDOW_MIN = 15;
export const FIRST_HOUR_MIN = 60;

/** The stage of the session the page is in, from the served phase: pre-open | open | first-hour | midday | last-hour |
 *  close | overnight; null when the phase cannot say (the strip is then not drawn: no guess). */
export function sessionStage(phase) {
  const t = phase?.times || {};
  switch (phase?.id) {
    case 'EARLY': case 'PREOPEN': return 'pre-open';
    case 'AUCTION': case 'POSTAUCTION': return 'close';
    case 'CLOSED': case 'WEEKEND': case 'HOLIDAY': return 'overnight';
    case 'SESSION': {
      if (!Number.isFinite(phase.minutes) || !Number.isFinite(t.open) || !Number.isFinite(t.cmClose)) return null;
      const since = phase.minutes - t.open;
      if (since < OPEN_WINDOW_MIN) return 'open';
      if (since < FIRST_HOUR_MIN) return 'first-hour';
      return phase.minutes >= t.cmClose - FIRST_HOUR_MIN ? 'last-hour' : 'midday';
    }
    default: return null;
  }
}

export const STAGE_TITLE = Object.freeze({
  'pre-open': 'Before the open', open: 'The open', 'first-hour': 'The first hour', midday: 'Midday', 'last-hour': 'The last hour',
  close: 'The close', overnight: 'Tonight and tomorrow',
});

const row = (key, question, short, sentence, href = null) => ({key, question, short, sentence, href});

/** The next open: the GIFT NIFTY estimate (an open ahead); `gapToo`: else today's indicative or actual gap. */
function openRow(view, gapToo = true) {
  const gift = giftLine(view.gift);
  const pct = Number(view.gift?.implied_gap_pct);
  if (gift) return row('open-gift', 'How will it open?', Number.isFinite(pct) ? moveText(pct, 1) : 'Estimated', gift);
  if (!gapToo) return null;
  const gap = view.gap;
  if (gap && Number.isFinite(gap.value)) return row('open-gap', 'How did it open?', moveText(gap.value, 2), `NIFTY 50 opened ${gap.text}.`, '/charts?symbol=NIFTY');
  return row('open-gap', 'How will it open?', 'Not yet', gap?.text || 'No opening figure yet.');
}

function dayRow(view) {
  const move = fromOpen(view.nifty, view.phase);
  if (!move) return null;
  const pts = `${move.pts >= 0 ? '+' : '−'}${Math.abs(move.pts).toLocaleString('en-IN', {maximumFractionDigits: 1})} points`;
  return row('day', 'How is the day going?', moveText(move.pct, 2), `NIFTY 50 is ${pts} (${moveText(move.pct, 2)}) from today's open.`, '/charts?symbol=NIFTY');
}

function eventsRow(view, nextSession = false) {
  const next = view.events?.nextListed || null;
  const today = (view.events?.groups || []).find(g => g.when === 'Today');
  const question = nextSession ? 'What is on next session?' : 'What is on today?';
  if (!next) return row('events', question, 'None listed', view.events?.detail || 'No events are listed.');
  const count = today && !nextSession ? today.items.length : null;
  return row('events', question, count !== null ? (count ? `${count} listed` : 'None today') : next.when,
    `${next.when}: ${next.text}${next.more > 0 ? ` (and ${next.more} more)` : ''}`);
}

function trendRows(view) {
  const trend = view.trend;
  if (!trend?.value) return [];
  const facts = trend.facts?.length ? ` It rests on: ${trend.facts.join('; ')}.` : '';
  const which = trend.other ? `${trend.read || ''}, not ${trend.other}` : trend.read || '';
  const lean = row('trend', 'Which way is it leaning?', trend.value, `Market trend: ${trend.value}${which ? ` (${which})` : ''}.${facts}`);
  const pulling = trend.pullback ? row('pullback', 'What changed since the morning?', 'Pulling back', `${trend.pullback}.`) : null;
  return [lean, ...(pulling ? [pulling] : [])];
}

/** The rows of the strip: [{key, question, short, sentence, href}], at most four, in the order a trader asks them.
 *  `view` is the Home view model (buildView). */
export function nowRows(view) {
  const stage = sessionStage(view?.phase);
  if (!stage) return {stage: null, title: '', rows: []};
  const day = dayRow(view);
  const by = {
    'pre-open': [openRow(view), eventsRow(view), ...trendRows(view)],
    open: [openRow(view), ...(day ? [day] : []), ...trendRows(view).slice(0, 1)],
    'first-hour': [...(day ? [day] : []), ...trendRows(view), eventsRow(view)],
    midday: [...(day ? [day] : []), ...trendRows(view), eventsRow(view)],
    'last-hour': [...(day ? [day] : []), eventsRow(view), ...trendRows(view).slice(0, 1)],
    close: [...(day ? [day] : []), ...trendRows(view).slice(0, 1)],
    overnight: [eventsRow(view, true), openRow(view, false)],
  };
  return {stage, title: STAGE_TITLE[stage], rows: by[stage].filter(Boolean).slice(0, 4)};
}
