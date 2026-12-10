// T-3774: the research notebook's words (GET /api/ideas/backtest/view/notebook, ideas/research_notebook.py): one row per rule
// the library tested or waits to test, with its window, costs, result, grade and what comes next. MAPPING ONLY: every
// figure and sentence is the server's; this file formats them and filters by a search. RESEARCH, not certified.
import {signedNumber} from '@/lib/ui-core/money.js';
import {familyName} from '@/lib/plain-words';
import {plainServed} from './works-model';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const monthYear = iso => {
  const m = /^(\d{4})-(\d{2})/.exec(String(iso || ''));
  return m && MONTHS[Number(m[2]) - 1] ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : '';
};
const count = n => (typeof n === 'number' && Number.isFinite(n) ? n.toLocaleString('en-IN') : '—');

/** T-4313 (2): a rule's title in plain words. The library's own title keeps its ids and its statistics ('FAST TUNED VARIANT of
 *  OSC_CCI_100 (... every try counted in Holm / BH)', 'baseline for BREAKOUT_FUT'); the row shows a plain line and keeps the
 *  full title on hover (`full`). */
export function plainRuleTitle(title) {
  // T-4313 (live 10 Dec: 'Retune (research-status My strategy owner-p1-index-calls-late)'): register names said in words
  return plainServed(String(title || '')
    .replace(/FAST TUNED VARIANT of [A-Z0-9_]+ \(one of (\d+) fixed fast settings picked ([^;)]*?) before any result; selection bias: every try counted in Holm \/ BH\)/,
      'A fast variant: one of $1 fixed fast settings picked $2 before any result, every try counted')
    .replace(/: baseline for ([A-Z0-9_]+)\s*$/, (_, id) => `: the baseline to compare ${familyName(id) || 'its idea type'} with`));
}

const TONE = {Proven: 'ok', 'Small edge': 'watch', 'No edge yet': 'mute', 'Not graded': 'mute'};

/** -> {state, reason?, label, headline, holdout, rows: [{key, title, source, windowText, scope, costs, trades, netText, net,
 *  grade, tone, verdict, next, search}], gaps} or {state: 'na', reason} / {state: 'loading'}. */
export function notebookModel(read) {
  const nb = read?.notebook;
  if (!nb) return {state: 'loading'};
  if (nb.state !== 'OK') return {state: 'na', reason: nb.reason || 'the notebook could not be built'};
  const h = nb.holdout || {};
  const rows = (nb.rows || []).map(r => ({
    key: r.key, title: plainRuleTitle(r.title), full: r.title, source: r.source,
    windowText: r.window ? `${monthYear(r.window.from)} to ${monthYear(r.window.to)} · ${count(r.window.sessions)} sessions` : 'No data window yet',
    scope: [r.scope, r.timeframe, r.side].filter(Boolean).join(' · '),
    costs: r.costs || 'not stated', trades: r.trades === null || r.trades === undefined ? '—' : count(r.trades),
    net: typeof r.mean_net_pct === 'number' ? r.mean_net_pct : null,
    netText: typeof r.mean_net_pct === 'number' ? signedNumber(r.mean_net_pct, 2, ' %') : '—',
    grade: r.grade_word, tone: TONE[r.grade_word] || 'mute', verdict: r.verdict, next: r.next_step || '', decay: r.decay || '',
    survivorship: Boolean(r.survivorship), search: String(r.search || '')}));
  return {state: 'ok', label: nb.label, rows, gaps: nb.gaps || [],
    headline: `${count(nb.count)} notebook rules, tested or not: ${Object.entries(nb.counts || {}).filter(([, n]) => n).map(([w, n]) => `${count(n)} ${w.toLowerCase()}`).join(', ')}`,
    holdout: h.reads === undefined ? '' : `The library's holdout (sessions kept out of every rule's development) was read ${count(h.reads)} time${h.reads === 1 ? '' : 's'} so far.`};
}

/** The rows a search keeps: every word typed must be in the row's words. Pure. */
export function filterNotebook(rows, query = '') {
  const words = String(query).toLowerCase().split(/\s+/).filter(Boolean);
  return words.length ? rows.filter(r => words.every(w => r.search.includes(w))) : rows;
}
