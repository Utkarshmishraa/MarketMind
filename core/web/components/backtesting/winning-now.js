// Owner 12 Nov 2026 ("make sure the user wins money"): Research › Idea types' "Winning now" card: which rules make money
// now, which do not survive the stress model, and what is still experimental. Every figure is served, from two existing
// reads: the families tab (core/ideas/backtest_view_parts.py: each idea type's grade and its last 60 sessions) and System ›
// Strategies (core/ideas/system_view/strategies.py: the research registry's latest experiments with their base and
// stress results, and the options-lane scenarios by maturity). Nothing is graded here. Research and modelled figures,
// labelled; never an alert, an approval or an order. Pure: no fetch, no clock.
import {percentOf, sentenceMoney} from '@/lib/ui-core/money.js';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const EDGE = new Set(['PROVEN', 'SMALL EDGE']);

// UI spec RR2: the lane result names the research registry sends, in words (the raw name stays in the row's sentence).
// WP-1: use lib/plain-words.js (the display-name map) for these once it has the lane result names.
const LANE_RESULT_NAMES = Object.freeze({'router plan': 'all scenarios together'});
const laneResultName = name => LANE_RESULT_NAMES[String(name).toLowerCase()] || name;

/** The options lane's results under the stress model (each result name once, newest experiment first). */
export function stressRows(strategies) {
  const pf = strategies?.performance;
  if (!pf || pf.status !== 'ok') return [];
  const seen = new Set(), out = [];
  for (const e of pf.experiments || []) {
    for (const r of e.results || []) {
      const name = String(r?.name || '');
      if (!/\bstress\b/i.test(name) || seen.has(name) || num(r.net) === null) continue;
      seen.add(name);
      const wins = r.net > 0;
      const label = laneResultName(name.replace(/\bstress\b/i, '').replace(/\s+/g, ' ').trim() || name);
      out.push({key: `stress-${name}`, testId: 'winning-stress', label: `Options lane · ${label}`, value: wins ? 'Wins under stress' : 'Loses under stress',
        level: wins ? 'info' : 'act', wins,
        sentence: `${e.name}: ${sentenceMoney(r.net, {sign: true})} over ${r.trades} trades with wider spreads and late fills`
          + `${num(r.win) !== null ? `, ${percentOf(r.win)} won` : ''}${num(r.pf) !== null ? `, profit factor ${r.pf}` : ''}. ${pf.label || ''}`.trim()});
    }
  }
  return out;
}

/** Idea types with an edge (Proven / Small edge), split by their last 60 sessions after costs. rows: familyRows(). */
export function edgeRows(rows) {
  return (rows || []).filter(r => EDGE.has(r.grade)).map(r => {
    const recent = num(r.raw?.recent?.last_60?.expectancy_rs);
    const now = recent !== null && recent > 0;
    return {key: `edge-${r.key}`, testId: 'winning-family', label: r.name, value: now ? 'Winning now' : 'Edge, not lately',
      level: now ? 'info' : 'watch', wins: now,
      sentence: `${r.badge.word}: ${r.result} a trade after costs over ${r.trades} trades; last 60 sessions `
        + `${recent === null ? 'not known' : `${sentenceMoney(recent, {sign: true})} a trade`}.`};
  }).sort((a, b) => Number(b.wins) - Number(a.wins));
}

/** The options-lane scenarios not approved yet (experimental, shadow-validated), one row per maturity (T-3404: ten
 *  "Scenario X · Experimental · off" rows said one thing ten times); every scenario and its switch is in the row's sentence. */
export function experimentalRows(strategies) {
  const mt = strategies?.maturity;
  if (!mt || mt.status !== 'ok') return [];
  return (mt.groups || []).filter(g => /experimental|shadow/i.test(String(g.maturity || '')) && (g.scenarios || []).length).map(g => {
    const list = g.scenarios, word = String(g.maturity).toLowerCase(), Word = `${word.charAt(0).toUpperCase()}${word.slice(1)}`;
    const on = list.filter(s => s.enabled).length;
    const one = list.length === 1;
    return {key: `exp-${word}`, testId: 'winning-experimental', label: one ? `Scenario ${list[0].id}` : `${list.length} ${word} scenarios`,
      value: one ? `${Word} · ${on ? 'on' : 'off'}` : `${Word} · ${on === list.length ? 'all on' : on ? `${on} on` : 'all off'}`, level: 'watch',
      sentence: `${list.map(s => `Scenario ${s.id} ${s.enabled ? 'on' : 'off'}`).join(', ')}: ${word}, so their alerts carry that word. Not approved for live money yet.`};
  });
}

/** The card's rows and its one-word chip. `strategiesFailed`: the System › Settings strategies read did not answer (its reason). */
export function winningNow({rows = [], strategies = null, strategiesFailed = ''} = {}) {
  const stress = stressRows(strategies), edges = edgeRows(rows), experimental = experimentalRows(strategies);
  const lines = [...stress, ...edges, ...experimental];
  if (strategiesFailed && !strategies) {
    lines.push({key: 'lane-unread', testId: 'winning-unread', label: 'Options lane', value: 'Could not be read', level: 'watch',
      sentence: `The research registry and scenarios could not be read: ${strategiesFailed}`});
  }
  const winning = [...stress, ...edges].filter(r => r.wins).length;
  // UI spec RR4 / X17: urgency follows the content. Research figures are never act-now: a card with something winning
  // is watch, one that says "None winning now" is info
  return {lines, winning, chip: winning ? `${winning} winning` : 'None winning now',
    urgency: winning ? 'watch' : 'info'};
}
