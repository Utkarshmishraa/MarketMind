// T-3774: the research notebook's words (GET /api/ideas/backtest/view/notebook, ideas/research_notebook.py): one row per rule
// the library tested or waits to test, with its window, costs, result, grade and what comes next. MAPPING ONLY: every
// figure and sentence is the server's; this file formats them and filters by a search. RESEARCH, not certified.
import {signedNumber} from '@/lib/ui-core/money.js';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const monthYear = iso => {
  const m = /^(\d{4})-(\d{2})/.exec(String(iso || ''));
  return m && MONTHS[Number(m[2]) - 1] ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : '';
};
const count = n => (typeof n === 'number' && Number.isFinite(n) ? n.toLocaleString('en-IN') : '—');

const TONE = {Proven: 'ok', 'Small edge': 'watch', 'No edge yet': 'mute', 'Not graded': 'mute'};

/** -> {state, reason?, label, headline, holdout, rows: [{key, title, source, windowText, scope, costs, trades, netText, net,
 *  grade, tone, verdict, next, search}], gaps} or {state: 'na', reason} / {state: 'loading'}. */
export function notebookModel(read) {
  const nb = read?.notebook;
  if (!nb) return {state: 'loading'};
  if (nb.state !== 'OK') return {state: 'na', reason: nb.reason || 'the notebook could not be built'};
  const h = nb.holdout || {};
  const rows = (nb.rows || []).map(r => ({
    key: r.key, title: r.title, source: r.source,
    windowText: r.window ? `${monthYear(r.window.from)} to ${monthYear(r.window.to)} · ${count(r.window.sessions)} sessions` : 'No data window yet',
    scope: [r.scope, r.timeframe, r.side].filter(Boolean).join(' · '),
    costs: r.costs || 'not stated', trades: r.trades === null || r.trades === undefined ? '—' : count(r.trades),
    net: typeof r.mean_net_pct === 'number' ? r.mean_net_pct : null,
    netText: typeof r.mean_net_pct === 'number' ? signedNumber(r.mean_net_pct, 2, ' %') : '—',
    grade: r.grade_word, tone: TONE[r.grade_word] || 'mute', verdict: r.verdict, next: r.next_step || '', decay: r.decay || '',
    survivorship: Boolean(r.survivorship), search: String(r.search || '')}));
  return {state: 'ok', label: nb.label, rows, gaps: nb.gaps || [],
    headline: `${count(nb.count)} rules: ${Object.entries(nb.counts || {}).filter(([, n]) => n).map(([w, n]) => `${count(n)} ${w.toLowerCase()}`).join(', ')}`,
    holdout: h.reads === undefined ? '' : `The library's holdout (sessions kept out of every rule's development) was read ${count(h.reads)} time${h.reads === 1 ? '' : 's'} so far.`};
}

/** The rows a search keeps: every word typed must be in the row's words. Pure. */
export function filterNotebook(rows, query = '') {
  const words = String(query).toLowerCase().split(/\s+/).filter(Boolean);
  return words.length ? rows.filter(r => words.every(w => r.search.includes(w))) : rows;
}
