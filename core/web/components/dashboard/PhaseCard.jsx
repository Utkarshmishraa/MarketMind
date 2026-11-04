'use client';
// T-2507 (design 8.2 / 8.6): the Dashboard's one phase card, replacing the Morning brief and Evening recap cards.
//   before the open   "Morning brief": yesterday's result (the plan's previous-session idea outcome, one line)
//   in the session    "Yesterday's result": the same line
//   after the close   "Evening recap": the session is over, with "Ideas today ›" (Desk › Review › Today, the home of the
//                     day's idea outcomes) and "Add evening notes ›" (Trades › History › Journal)
//   weekend / holiday "Last session": the last session's ideas, this week's result and the evening notes, as links
// The market itself (levels, calendar, sectors, movers) is on this page's own cards; India VIX and the index prices are in
// the header strip; the plan's levels are the NIFTY plan card's. Pure view + markup; display only, never a signal.
import {dayLabel} from '@/lib/market-calendar';
import {yesterdayLine} from './model';
import {briefLine} from '@/lib/ui-core/tomorrow-watchlist.js';
import {EVENING_NOTES_HREF} from '@/components/personal/evening-notes';
import styles from './Dashboard.module.css';

export const PHASE_LINKS = Object.freeze({
  ideasToday: {href: '/orchestrator?review=today', text: 'Ideas today ›'},
  lastIdeas: {href: '/orchestrator?review=today', text: 'Last session\'s ideas ›'},
  week: {href: '/personal-trades?tab=history', text: 'This week\'s result ›'},
  notes: {href: EVENING_NOTES_HREF, text: 'Add evening notes ›'},
});

/**
 * T-2764 (owner 4 Nov): the GIFT NIFTY implied-open line, market-data's ONE estimate as served (its words, label RESEARCH
 * until proven); only while an open is ahead (status OK), else no line. Display only, never a signal.
 */
export function giftLine(gift) {
  return gift && gift.status === 'OK' && typeof gift.line === 'string' && gift.line ? gift.line : null;
}

/** The phase card for the market phase (lib/session-phase.js ids): {title, lines, links, asOf} or null. */
export function phaseCardView(phase, plan, gift = null) {
  const view = phaseCardBase(phase, plan);
  const line = giftLine(gift);
  return view && line ? {...view, lines: [line, ...view.lines]} : view;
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
    return {title: 'Morning brief', lines: watch ? [y.text, watch] : [y.text], links: [], asOf: y.asOf};
  }
  if (['SESSION', 'AUCTION', 'POSTAUCTION'].includes(id)) return {title: 'Yesterday\'s result', lines: [y.text], links: [], asOf: y.asOf};
  return null;
}

export default function PhaseCard({view}) {
  return <div data-testid="phase-card">
    {view.lines.map(l => <p key={l} className={styles.line}>{l}</p>)}
    {view.links.length ? <p className={styles.line}>{view.links.map((l, i) => <span key={l.text}>{i ? ' · ' : ''}<a href={l.href}>{l.text}</a></span>)}</p> : null}
  </div>;
}
