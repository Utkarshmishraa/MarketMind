'use client';
// T-2507 (design 8.2 / 8.6): the Dashboard's one phase card, replacing the Morning brief and Evening recap cards.
//   before the open   "Morning brief": yesterday's result (the plan's previous-session idea outcome, one line)
//   in the session    "Yesterday's result": the same line
//   after the close   "Evening recap": the session is over, with "Ideas today ›" (Desk › Review › Today, the home of the
//                     day's idea outcomes) and "Add evening notes ›" (Trades › History › Journal)
//   weekend / holiday "Last session": the last session's ideas, this week's result and the evening notes, as links
// The market itself (levels, calendar, sectors, movers) is on this page's own cards; India VIX and the index prices are in
// the header strip; the plan's levels are the NIFTY plan card's. Pure view + markup; display only, never a signal.
import {dayLabel, isIsoDay} from '@/lib/market-calendar';
import {istClock, istDate, istDateKey} from '@/lib/ist-format';
import {planLevel} from '@/lib/ui-core/nifty-plan.js';
import {marketTrend, yesterdayLine} from './model';
import {briefLine} from '@/lib/tomorrow-watchlist.js';
import {EVENING_NOTES_HREF} from '@/components/trades/evening-notes';
import styles from './Dashboard.module.css';

export const PHASE_LINKS = Object.freeze({
  ideasToday: {href: '/orchestrator?review=today', text: 'Ideas today ›'},
  lastIdeas: {href: '/orchestrator?review=today', text: 'Last session\'s ideas ›'},
  week: {href: '/personal-trades', text: 'This week\'s result ›'},
  notes: {href: EVENING_NOTES_HREF, text: 'Add evening notes ›'},
});

/**
 * T-2764 (owner 4 Nov): the GIFT NIFTY implied-open line, market-data's ONE estimate as served (its words, label RESEARCH
 * until proven); only while an open is ahead (status OK), else no line. Display only, never a signal.
 */
export function giftLine(gift) {
  return gift && gift.status === 'OK' && typeof gift.line === 'string' && gift.line ? gift.line : null;
}

/** The Morning brief's place on the page: the NIFTY plan card links to it before the open (T-2860). */
export const MORNING_BRIEF_ANCHOR = 'morning-brief';

// "(close of 4 Nov)" for a figure of an earlier session's close, "(read 09:05)" for one read today; '' when undated.
// T-2861 (live 12 Nov 09:03): a CLOSED figure read before today's open carries today's read time as as_of, so its date
// is the read day, not the close; the session whose close it is is the plan's levels session (closeSession) when served.
function figureWhen(asOf, source, today, closeSession = null) {
  const day = asOf ? istDateKey(asOf) : null;
  if (!day) return '';
  const closed = /CLOSED/.test(String(source || ''));
  if (closed && isIsoDay(closeSession) && closeSession < day) return ` (close of ${istDate(`${closeSession}T12:00:00+05:30`)})`;
  return day !== today || closed ? ` (close of ${istDate(asOf)})` : ` (read ${istClock(asOf)})`;
}

/**
 * T-2860 / T-2861 (live 5 Nov 09:07: the bias was a KPI tile outside the brief, and the brief had no OI wall, max pain or
 * previous close): before the open the brief carries the market trend and the levels the session starts from, each
 * with the session whose close it is ("close of 4 Nov"). All served by the pre-market plan (morning_brief.bias,
 * morning_brief.levels.option_interest, backdrop.indices.NIFTY.pdc / levels_session); words only, never a signal.
 */
export function briefMarketLines(plan, today = null) {
  const lines = [];
  const trend = marketTrend(plan);
  if (trend.value) lines.push(`Market trend: ${trend.value}${trend.stale ? ` · ${trend.stale}` : ''}`);
  const nifty = plan?.backdrop?.indices?.NIFTY || null;
  const pdc = planLevel(nifty?.pdc);
  const closeSession = isIsoDay(nifty?.levels_session) ? nifty.levels_session : null;
  if (pdc) {
    const day = isIsoDay(nifty.levels_session) ? istDate(`${nifty.levels_session}T12:00:00+05:30`) : '';
    lines.push(`NIFTY previous close ${pdc}${day ? ` (close of ${day})` : figureWhen(nifty.pdc_as_of, nifty.pdc_source, today)}`);
  }
  const oi = plan?.morning_brief?.levels?.option_interest;
  const by = label => (Array.isArray(oi) ? oi.find(r => r?.label === label && (r.text || planLevel(r.value))) : null) || null;
  const res = by('OI resistance'), sup = by('OI support'), pain = by('max pain');
  const txt = r => r.text || planLevel(r.value);
  if (res || sup) {
    const first = res || sup;
    lines.push(`NIFTY OI walls: ${[res ? `resistance ${txt(res)}` : '', sup ? `support ${txt(sup)}` : ''].filter(Boolean).join(' · ')}${figureWhen(first.as_of, first.source, today, closeSession)}`);
  }
  if (pain) lines.push(`NIFTY max pain ${txt(pain)}${figureWhen(pain.as_of, pain.source, today, closeSession)}`);
  return lines;
}

const HELD_NAMES = 6;   // names shown before "+N more"

/** Ideas held to the next open as ONE line (owner 10 Nov: the card printed a sentence per idea, a page long):
 * "Held overnight 40 ideas on 12 contracts: 31 with the GIFT NIFTY open, 3 against · TATAPOWER 360 CE, NAUKRI 1200 CE … +6 more". Pure. */
export function heldLine(rows) {
  const list = Array.isArray(rows) ? rows.filter(r => r && r.line) : [];
  if (!list.length) return '';
  const names = [...new Set(list.map(r => String(r.line).split(',')[0].trim()).filter(Boolean))];
  const n = side => list.filter(r => r.gap_side === side).length;
  const sides = [n('with') && `${n('with')} with the GIFT NIFTY open`, n('against') && `${n('against')} against`,
    n('flat') && `${n('flat')} no gap`].filter(Boolean).join(', ');
  const shown = names.slice(0, HELD_NAMES).join(', ') + (names.length > HELD_NAMES ? ` +${names.length - HELD_NAMES} more` : '');
  const what = list.length === names.length ? `${list.length}` : `${list.length} ideas on ${names.length} contracts`;
  return `Held overnight ${what}${sides ? `: ${sides}` : ''} · ${shown}`;
}

/** The phase card for the market phase (lib/session-phase.js ids): {title, lines, links, asOf} or null. */
export function phaseCardView(phase, plan, gift = null) {
  const view = phaseCardBase(phase, plan);
  const line = giftLine(gift);
  const held = heldLine(plan?.held_overnight?.rows);
  const top = [...(line ? [line] : []), ...(held ? [held] : [])];
  return view && top.length ? {...view, lines: [...top, ...view.lines]} : view;
}

function phaseCardBase(phase, plan) {
  const id = phase?.id;
  if (id === 'WEEKEND' || id === 'HOLIDAY') {
    return {title: 'Last session', lines: [phase.last ? `Last session: ${dayLabel(phase.last)}` : 'Last session not known (calendar unread)'],
      links: [PHASE_LINKS.lastIdeas, PHASE_LINKS.week, PHASE_LINKS.notes], asOf: null};
  }
  if (id === 'CLOSED') {
    const session = plan?.evening_recap?.session || phase.date;
    return {title: 'Evening recap', lines: [`Session of ${dayLabel(session)} is over: the cards here show its closing figures.`],
      links: [PHASE_LINKS.ideasToday, PHASE_LINKS.notes], asOf: null};
  }
  if (!plan) return null;
  const y = yesterdayLine(plan);
  if (id === 'EARLY' || id === 'PREOPEN') {
    const watch = briefLine(plan.morning_brief);   // T-2771: "Tomorrow's watchlist: 12 picks for today" (RESEARCH)
    return {title: 'Morning brief', anchor: MORNING_BRIEF_ANCHOR,
      lines: [...briefMarketLines(plan, phase.date), y.text, ...(watch ? [watch] : [])], links: [], asOf: y.asOf};
  }
  if (['SESSION', 'AUCTION', 'POSTAUCTION'].includes(id)) return {title: 'Yesterday\'s result', lines: [y.text], links: [], asOf: y.asOf};
  return null;
}

export default function PhaseCard({view}) {
  return <div data-testid="phase-card" id={view.anchor || undefined}>
    {view.lines.map(l => <p key={l} className={styles.line}>{l}</p>)}
    {view.links.length ? <p className={styles.line}>{view.links.map((l, i) => <span key={l.text}>{i ? ' · ' : ''}<a href={l.href}>{l.text}</a></span>)}</p> : null}
  </div>;
}
