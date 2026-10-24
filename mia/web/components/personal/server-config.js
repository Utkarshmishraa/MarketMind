// T-391 (server only; imported by app/personal-trades/page.jsx): the config facts Personal trades labels, read from
// MIA's own files at request time through the one web config reader (lib/server/mia-config, T-1208). It derives the
// Dashboard values (session schedule, NSE holiday calendar
// market_calendar.json, risk.yaml entry rules, quote_stale_seconds) and adds the plan exit and its reminder
// (early_exit.yaml time_stop), the Zerodha F&O MIS square-off and its charge (broker_rules.yaml), the session start the
// opening no-trade minutes count from, the chase limit and the index list (risk.yaml). Nothing is hard-coded: a file or
// key that cannot be read comes back null and the page shows UNAVAILABLE.
import {DASHBOARD_FILES, dashboardConfig} from '../dashboard/server-config';
import {eraFor, hmText, istNow, resolveTime} from '../dashboard/schedule';
import {configDir, nestedValue as nested, readConfigFiles, sectionValue} from '@/lib/server/mia-config';

export async function loadPtConfig(dir = configDir()) {
  const files = await readConfigFiles(dir, {keys: [...DASHBOARD_FILES, 'earlyExit', 'broker']});
  const base = dashboardConfig(files);
  const {risk: riskText, earlyExit: exitText, broker: brokerText} = files;
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : (v != null && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null));
  const str = v => (typeof v === 'string' && v ? v : null);
  const exempt = sectionValue(riskText, 'idea_gate', 'ban_exempt_underlyings');
  // T-873 / T-874: anchors ('INDEX.close', 'CM_CAS.open') resolved in today's schedule era, so the page compares HH:MM
  const era = base.schedule ? eraFor(base.schedule, istNow(Date.now())?.date) : null;
  const clock = v => {
    const s = str(v);
    if (!s) return null;
    const minutes = resolveTime(era, s);
    return Number.isFinite(minutes) ? hmText(minutes) : null;
  };
  return {
    calendar: base.calendar,
    schedule: base.schedule,   // T-906: the manual journal's fill window (trading_window of the trade's own session)
    staleSeconds: base.staleSeconds,
    loadedAt: base.loadedAt,
    facts: {
      planExit: clock(sectionValue(exitText, 'time_stop', 'last_exit_ist')),
      planExitReminderMin: num(sectionValue(exitText, 'time_stop', 'minutes_before')),
      misFo: nested(brokerText, 'zerodha', 'mis_square_off_ist', 'fo'),
      squareOffCharge: num(nested(brokerText, 'zerodha', 'auto_square_off_charge', 'rupees_per_order')),
      squareOffGstPct: num(nested(brokerText, 'zerodha', 'auto_square_off_charge', 'gst_pct')),
      marketOpen: clock(sectionValue(riskText, 'idea_gate', 'market_open_ist')),
      openingMinutes: base.rules?.openingMinutes ?? 0,   // T-874: the owner's opening no-trade window is removed (null = none)
      lastEntry: clock(base.rules?.lastEntry),
      chasePct: num(sectionValue(riskText, 'entry', 'max_premium_chase_percent')),
      indices: Array.isArray(exempt) ? exempt.map(String) : null,
    },
  };
}
