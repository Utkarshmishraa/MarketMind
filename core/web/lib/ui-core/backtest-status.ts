// T-2079 (live 29 Oct: the Desk said "Backtest results from 28 Oct · not current" with no reason while 28 Oct was the last
// session; the Backtest page said "older rules"): the ONE wording of how current the backtest results are, shared by the
// Desk banner (lib/desk-logic/desk-view.js backtestLine) and the Backtest page (components/backtesting). Input: the
// server's freshness verdict (GET /desk/day-policy backtest_results = GET /backtest/families freshness, from
// orchestrator/backtest_freshness.py: state, stale, covered_through, partial_series, rules {state, rebuild {eta}}).
// Pure ES module (no DOM, no fetch); display only: it never changes a verdict.
import {isoText} from './fact-format';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const day = (d: unknown): string | null => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ''));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : null;
};
const hhmm = (iso: unknown, now: number): string | null => (/(\d{2}:\d{2}) IST$/.exec(isoText(iso, now)) || [])[1] || null;   // IST HH:MM
/** "COROMANDEL, CUB, DATAPATTNS and 4 more" */
export function seriesText(symbols: unknown, show: number = 3): string {
  const list = Array.isArray(symbols) ? symbols.filter(Boolean) : [];
  if (!list.length) return '';
  const head = list.slice(0, show).join(', ');
  return list.length > show ? `${head} and ${list.length - show} more` : head;
}

/**
 * {kind, short, text, tone} for a freshness verdict. kind: 'unavailable' | 'rules' | 'stale' | 'partial' | 'current'.
 * `short` is the one or two words a KPI shows, `text` the whole sentence a banner shows; `tone` 'ok' | 'act'.
 * `olderRules`: the Backtest families read says the shown results were built for older rules (state OLDER_VERSION),
 * when the verdict carries no rules block.
 */
export type BacktestStatus = {kind: string; short: string; tone: string; text: string};
export function backtestStatus(fresh: Served | null | undefined, {now = Date.now(), olderRules = false}: {now?: number; olderRules?: boolean} = {}): BacktestStatus {
  const f: Served = fresh || {};
  const through = day(f.covered_through);
  if (!fresh || f.state === 'UNAVAILABLE') {
    return {kind: 'unavailable', short: 'not known', tone: 'act',
      text: `Backtest results not available${f.message ? `: ${String(f.message).replace(/^Backtest results (unavailable|freshness unknown)[:\s]*/i, '')}` : ''}`};
  }
  const rules = f.rules || {};
  if (rules.state === 'CHANGED' || (olderRules && rules.state !== 'CURRENT')) {
    const built = day(rules.finished_at) || through;
    const since = built ? ` (${built})` : '';
    const rb = rules.rebuild;
    const eta = rb?.eta ? hhmm(rb.eta, now) : null;
    const progress = rb && rb.total ? ` (${rb.done} of ${rb.total})` : '';
    const what = rb ? `rebuild running${eta ? `, done ~${eta}` : progress}` : 'no rebuild is running, the previous results are shown';
    return {kind: 'rules', short: 'rules changed', tone: 'act', text: `Rules changed since the last run${since}: ${what}`};
  }
  const p = f.partial_series || {};
  const from = through ? ` through ${through}` : '';
  if (f.stale !== false && f.state === 'PARTIAL') {   // the server's line names the layers and the short series
    const which = f.data_coverage?.line || (p.count ? `${(p.layers || []).join(' and ')} short for ${seriesText(p.symbols)}` : 'some data stops before the newest session');
    return {kind: 'partial', short: 'partial', tone: 'act', text: `Backtest results${from} are partial: ${which}`};
  }
  if (f.stale !== false) {   // fail closed: a verdict that does not say "not stale" is not current
    return {kind: 'stale', short: 'not current', tone: 'act',
      text: `Backtest results are ${through ? `from ${through}` : 'not current'}: the after-close run did not finish${f.running_since ? '; a run is in progress now' : ''}`};
  }
  const note = f.state === 'PARTIAL' && p.count ? ` · ${p.count} series a few bars short (${seriesText(p.symbols)})` : '';
  return {kind: 'current', short: 'current', tone: 'ok', text: `Backtest results current${from}${note}`};
}
