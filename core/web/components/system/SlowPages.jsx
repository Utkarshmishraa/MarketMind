// dev perf capture: System › Health "Slow pages and APIs" card. It draws the operations board's `slow` section,
// the same answer as GET /api/ideas/operations/slow (decisions market_observability/page_timing.py: one over-budget rule for
// this card, the API and the board's INCIDENT), so it adds no read. Worst first, in plain words ("Options takes 6.5 s to
// finish (budget 2.0 s); slowest read: ATM signals 1.5 s"). No card when the capture is off (its switch
// is deploy/ops.conf PERF_CAPTURE_ENABLED) or the board does not carry it. Retire: docs/ARCHITECTURE.md section 11 "Retire the dev perf capture".
import {Chip} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {fmtMs} from '@/components/system/board-model';
import {PAGE_NAMES} from '@/lib/page-names';
import {indexName, isIndex} from '@/lib/indices';
import styles from './SystemScreens.module.css';

const LIMIT = 8;
const SERVICE = {ideas: 'Ideas', trades: 'Trades', market: 'Market data', 'market-data': 'Market data', broker: 'Kite', ai: 'AI', system: 'System', zerodha: 'Kite', kite: 'Kite'};
// T-3963 (live 17 Nov 2026: 'Ideas · desk idea {event id}', 'Option-chart · candles {symbol}', 'Kite · zerodha candles
// history', 'Kite · zerodha chart mine'): a route's placeholder is not a word, a service's other name is not said after
// it, and "mine" is the owner's own list
// T-3963 (live 19 Nov: 'Market data · buildup lab timeline Bank NIFTY', 'Price vs oi · data'): the Option chain tools by the
// names the page gives them
const PART_WORDS = {mine: 'yours', desk: 'Ideas page', zerodha: 'Kite', kite: 'Kite', 'buildup-lab': 'build-up by strike',
  'price-vs-oi': 'price vs positions', 'smart-oi': 'position flow', oi: 'positions',
  'ui-prefs': 'display settings'};
const isPlaceholder = w => /^\{.*\}$|^:\w+$|^%7B.*%7D$/i.test(w);
/** UI refinement S3 (review of 16 Nov 2026: "Mine", "View", "History" with no context): a read as "Service · part". */
export function readName(i) {
  const raw = String(i.label || i.name || i.id || 'Read');
  const path = /\/api\/([a-z-]+)\/([^\s?]+)/.exec(String(i.id || i.path || ''));
  if (!path) return raw;
  const svc = SERVICE[path[1]] || (w => w.charAt(0).toUpperCase() + w.slice(1))(path[1].replace(/-+/g, ' '));
  const part = path[2].split('/').filter(Boolean).filter(w => !/^(view|v\d)$/.test(w) && !isPlaceholder(w))
    // T-4227 (live 19 Nov: 'BANKNIFTY', 'NIFTYFPI' in the names): an index in the route is said by its one display name
    .map(w => (isIndex(w) ? indexName(w) : PART_WORDS[w] || w.replace(/[-_]+/g, ' '))).filter(w => w !== svc && w !== `${svc} page`).join(' ');
  return part ? `${svc} · ${part}` : svc;
}

// T-3809 (System page 17 Nov 2026: 51 rows, "Trades · personal strategy workbench" twice, the worst ones single reads):
// the nearest-rank p95 of fewer than this many reads is the slowest single read
const FEW_READS = 20;
const windowOf = i => (i.over_recent ? i.recent : i.day) || {};
/** A row whose median is inside its budget and whose p95 is one read of a few: one slow read, not a slow read path. */
export function isSingleSlowRead(i) {
  if (i.incident) return false;
  const w = windowOf(i);
  const n = Number(w.n), p50 = Number(w.p50_ms), budget = Number(i.budget_ms);
  return Number.isFinite(n) && n < FEW_READS && Number.isFinite(p50) && Number.isFinite(budget) && p50 <= budget;
}
/** The browser's read of a route and the service's own answer to it are ONE row (the read, with the service's time). */
export function mergeRoutes(items) {
  const reads = items.filter(i => i.kind === 'read');
  const used = new Set();
  const server = new Map();
  for (const a of items.filter(i => i.kind === 'api' && i.route)) {
    const read = reads.find(r => String(r.id) === String(a.route) || String(r.id).endsWith(String(a.route)));
    if (read && !server.has(read)) { server.set(read, a); used.add(a); }
  }
  // review S4: the merged row keeps an incident from either side (the read's or the service's own answer)
  return items.filter(i => !used.has(i)).map(i => (server.has(i) ? {...i, server: server.get(i), incident: Boolean(i.incident || server.get(i).incident)} : i));
}

/** The card's facts from board.slow: null when there is no card to draw. */
export function slowView(slow) {
  if (!slow || slow.enabled !== true) return null;
  const merged = mergeRoutes(Array.isArray(slow.items) ? slow.items : []);
  // steady slow reads first, then the single slow reads (listed, never hidden, never act now).
  // T-3963 (live 17 Nov 2026: 6.1 s and 4.1 s rows under a 557 ms one): inside each group an incident leads and then the
  // slowest shown time, so the list reads slowest first; a single slow read says "once" beside its time
  const shownMs = i => Number(i.p95_ms ?? i.ms) || 0;
  const slowestFirst = (a, b) => Number(Boolean(b.incident)) - Number(Boolean(a.incident)) || shownMs(b) - shownMs(a);
  const items = [...merged.filter(i => !isSingleSlowRead(i)).sort(slowestFirst), ...merged.filter(isSingleSlowRead).sort(slowestFirst)];
  const steady = items.filter(i => !isSingleSlowRead(i)).length;
  // T-4227 (live 19 Nov: 'unsorted'): the rows that fit are chosen steady reads first (a single slow read never hides a
  // steady one), but the card shows them in one order: an incident first, then the slowest time down
  const shown = items.slice(0, LIMIT).sort(slowestFirst);
  const rows = shown.map(i => {
    const single = isSingleSlowRead(i);
    const w = windowOf(i);
    const base = i.kind === 'page' && PAGE_NAMES[i.id] ? String(i.text || '').replace(String(i.label || ''), PAGE_NAMES[i.id]) : String(i.text || '');
    const serverText = i.server ? `; the service itself answers in ${fmtMs(i.server.p95_ms ?? i.server.ms) || '—'} (p95)` : '';
    return {
      id: `${i.kind}:${i.id}`, kind: i.kind, incident: Boolean(i.incident), single,
      // the glance row's name and its slow-reply time; the server's sentence opens in the drawer
      name: i.kind === 'page' && PAGE_NAMES[i.id] ? PAGE_NAMES[i.id] : readName(i),
      time: `${fmtMs(i.p95_ms ?? i.ms) || '—'}${single ? ' once' : ''}`,
      // the page's own name from the web app's one page list; the server text keeps everything after it
      text: single
        ? `One slow read: usually ${fmtMs(w.p50_ms) || '—'}; the slowest of ${w.n} took ${fmtMs(i.p95_ms ?? i.ms) || '—'}${serverText}. ${base}`
        : `${base}${serverText}`,
    };
  });
  const incidents = Number(slow.incidents) || 0;
  const views = slow.samples?.page_views_day;
  return {
    rows, more: Math.max(0, items.length - rows.length), incidents, steady, single: items.length - steady,
    chip: incidents ? ['incident', 'crit'] : steady ? ['over budget', 'act'] : items.length ? ['single slow reads', 'ok'] : ['within budget', 'ok'],
    empty: items.length ? null : `Every page, data read and service API is within its budget${Number.isFinite(views) ? ` (${views} page views in the last ${slow.windows?.long_hours ?? 24} h)` : ''}.`,
    error: slow.error ? 'The page and API timings could not be read this time.' : null,
  };
}

/** worst first, one glance row each (the page or read, its slow-reply time); the sentence opens in the drawer. */
export function SlowPagesBody({view}) {
  const rows = [
    ...(view.error ? [{key: 'error', label: 'Timings', value: 'Not read', level: 'watch', sentence: view.error}] : []),
    ...(view.empty ? [{key: 'none', label: 'Every page and read', value: 'Within budget', level: 'info', sentence: view.empty}]
      : view.rows.map(r => ({key: r.id, testId: `slow-${r.id}`, label: r.name, value: r.time, level: r.incident ? 'act' : r.single ? 'info' : 'watch', sentence: r.text}))),
  ];
  return <div data-testid="system-slow" data-incidents={view.incidents}>
    <GlanceRows scope="slow" label="Slow pages and reads, slowest first; a single slow read says once beside its time" rows={rows} />
    {view.more ? <p className={styles.line}>{view.steady} slow, {view.single} single slow read{view.single === 1 ? '' : 's'}; {view.more} more not shown</p> : null}
  </div>;
}

/** The PageLayout card, or null; `urgent` = something is over budget (System places it with the act-now cards).
 *  UI refinement S3 / X17: `offMarket` (the shell's session) makes it watch, never act now, and no incident chip. */
export function slowCard(board, {offMarket = false} = {}) {
  const view = slowView(board?.slow);
  if (!view) return null;
  const chip = offMarket && view.chip[0] === 'incident' ? ['over budget', 'act'] : view.chip;
  return {id: 'slow', title: 'Slow pages and APIs', urgent: (view.steady > 0 || view.incidents > 0) && !offMarket, watch: view.steady > 0 || view.incidents > 0, chip: <Chip tone={chip[1]}>{chip[0]}</Chip>,
    asOf: board?.slow?.computed_at || null, staleAfterS: 120, body: <SlowPagesBody view={view} />};
}
