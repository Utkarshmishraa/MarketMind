// Owner reports 19 Nov 2026 (19:08 and 19:31 IST, market closed since 15:30): "plan exit alert is ringing even now", and a Critical
// line "BAJAJFINSV DEC 1880 CE · Still holding after your plan ended ... 3 h 20 min" still on screen. What the market is doing for
// the alert surfaces, from the web's ONE session check (lib/trading-window.js marketSession over the session schedule the shell
// serves from core/shared/session.py: the shell's one config/context read, hooks/query-core useServedSchedule). It runs on the clock
// at each use, so a tab whose status reads are paused (hidden) is still right. 'open' | 'closed' | 'unknown'; unknown (schedule not
// read, day not verified) never counts as closed: a protective alert is not calmed on a guess. No time of day is written here.
// Pure; decision support only: nothing here acknowledges, hides or orders anything.
import {marketSession} from '../../lib/trading-window.js';
import {effectContractName} from './surfaces';

/** 'open' | 'closed' | 'unknown' at `now` for the served session schedule (null: not read yet = unknown). */
export const marketState = (schedule, now) => marketSession({schedule}, now).state;

const SYSTEM_EVENTS = new Set(['SERVICE_DOWN', 'CAPTURE_LOSS', 'KITE_LOGIN', 'BACKUP_DRIVE_MISSING', 'NEWS_SOURCE_SILENT']);
const EXIT_EVENTS = new Set(['PLAN_EXIT_REACHED', 'PLAN_EXIT_NEAR', 'PLAN_EXIT_OVERDUE', 'TIME_EXIT', 'EXPIRY_EXIT']);
/** A critical alert on your trade (not system health, not an idea): the kind that rings and flashes while the market is open. */
const isTradeCritical = (e) => Boolean(e) && e.severity === 'critical' && !SYSTEM_EVENTS.has(e.event) && !e.service && !e.capture
  && !e.drive && !e.feed && !e.everyEvent && e.flow !== 'group' && e.flow !== 'summary';

/** The calm sentence for a trade alert still open after the close. */
export function afterCloseText(e) {
  const name = effectContractName(e) || String(e?.symbol || '').trim() || 'Your position';
  const what = EXIT_EVENTS.has(e?.event) ? 'was held past its plan exit' : e?.event === 'STOP_HIT' ? 'reached your stop' : 'still needs your decision';
  return `Open after the close: ${name} ${what} (for your next session).`;
}

/** Owner 19 Nov 2026 (the Critical line with "3 h 20 min" counting on past the close): once the market is 'closed', a critical alert
 *  on your trade stays listed, calm: warn tier, no flash, no sound, its own sentence and no counter ({afterClose}). Critical styling,
 *  the flash and the sound stay while the market is open and for system health alerts; an 'unknown' state changes nothing. Pure. */
export function calmAfterClose(effects, market) {
  if (market !== 'closed') return effects;
  return (effects || []).map((e) => {
    if (!isTradeCritical(e)) return e;
    const text = afterCloseText(e);
    return {...e, severity: 'warn', afterClose: true, sound: null, banner: false, visual: e.visual === 'none' ? 'none' : 'static', label: text, detail: text, text,
      parts: {subject: '', message: text, late: ''}, lateText: '', late: false};
  });
}
