// T-3273: the research library's cells by market type (T-3249 `market_cells`: rule x timeframe x side x the market type
// at the signal) as table rows, and how many rules wait for the next night's budget. Pure: every grade and figure is the
// server's (core/backtest/research_rules.py view); this only names and formats them.
import {fixed, percentOf, signedNumber} from '@/lib/ui-core/money.js';
import {GRADE_BADGE} from './my-strategy-model';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const MARKET = {TREND_UP: 'Trending up', RANGE: 'Range', TREND_DOWN: 'Trending down'};
const SIDE = {long: 'Long', short: 'Short', CE: 'Calls', PE: 'Puts'};
const TF = tf => (/^\d+m$/.test(String(tf)) ? `${String(tf).slice(0, -1)} min` : tf === 'day' ? 'Day' : String(tf || '—'));
const GROUP = name => (/_INDEX$/.test(name) ? 'index' : /_STOCKS$/.test(name) ? 'stocks' : '');

/** A rule's short name from its title ("CCI(10): up through..." -> "CCI(10)") and its universe (index or stocks). */
export function ruleName(rule, title) {
  const head = String(title || '').split(':')[0].trim();
  const scope = GROUP(String(rule || ''));
  return `${head || 'Rule'}${scope ? ` · ${scope}` : ''}`;
}

/** One table row per market cell, the server's order (an edge first). */
export function marketCellRows(body) {
  const titles = Object.fromEntries((body?.rules || []).map(r => [r.name, r.title]));
  return (Array.isArray(body?.market_cells) ? body.market_cells : []).map(c => {
    const mean = num(c.mean_net_pct), edge = num(c.edge_over_control_pct);
    return {key: `${c.rule}|${c.line}`, name: ruleName(c.rule, titles[c.rule] || c.rule), title: titles[c.rule] || '',
      detail: String(titles[c.rule] || '').includes(':') ? String(titles[c.rule]).slice(String(titles[c.rule]).indexOf(':') + 1).trim() : '',   // T-4290: what the name's "My strategy (live)" stands for
      grade: c.tier || null, badge: GRADE_BADGE[c.tier] || {word: 'Not scored', tone: 'mute'},
      timeframe: TF(c.timeframe), side: SIDE[c.side] || String(c.side || '—'), market: MARKET[c.market_type] || 'Not known',
      trades: num(c.n) === null ? '—' : fixed(c.n, 0), win: num(c.win_pct) === null ? '—' : percentOf(c.win_pct / 100),
      mean: mean === null ? '—' : signedNumber(mean, 2, '%'), tone: mean === null ? 'none' : mean > 0 ? 'gain' : mean < 0 ? 'loss' : 'none',
      edge: edge === null ? 'No control' : signedNumber(edge, 2, '%')};
  });
}

/** Rules that did not fit tonight's budget (they keep their last result and run first next night). */
export const waitingCount = body => (body?.rules || []).filter(r => r.state === 'WAITING_BUDGET' && !String(r.name || '').startsWith('CONTROL_')).length;
