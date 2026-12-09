// @vitest-environment node
// T-4333 stage 1 (owner 21 Nov 2026: "show what is working on our strategies pages first, then the other scenarios"): Research › Results'
// "What works so far" and "Other scenarios tested" cards from GET /api/ideas/backtest/view/works. Behaviour only, no pixels: the
// first card comes first, ranks best first by the server's tiers, says plainly which of our own idea types gave good results (good or
// bad), says exactly how many pass each check and "None passes every check" while none does, carries the grade chip and the measured
// figures (R, R-squared, Kelly, Monte Carlo, doubling) in plain words and no internal codes; a part still being built says so; an
// unreadable one says why. SIMULATED rows shaped like the server's.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {worksModel, filterWorks, plainLine, TIER_ORDER} = await import('../components/backtesting/works-model.js');
const {worksCard, otherScenariosCard} = await import('../components/backtesting/WorksCard.jsx');
const {resultsCards} = await import('../components/backtesting/ResultsTab.jsx');

const RISK = {state: 'OK', unit: 'average loss', unit_words: 'x', mean_r: 0.34, r2_cumulative_r: 0.97, r2_equity: null,
  kelly: {full: 0.27, half: 0.13, quarter: 0.07, p05: 0.2, p95: 0.33, overbet_risk: true},
  monte_carlo: {block: {paths: 5000, trades: 250, p_loss: 0.0002, p_ruin: 0.0, max_drawdown: {p95: 0.12}}},
  doubling: {fixed: {p_drawdown_over_half: 0.0}, doubling_after_loss: {p_drawdown_over_half: 0.21}}};
const rule = (key, tier, extra = {}) => ({key, kind: 'RULE_LINE', rank: 1, tier, name: `Title of ${key}`, line: 'day · long · TREND_UP', rule: key, universe: 'NIFTY', frame: '5-minute bars',
  vehicle: 'Futures round trip on cash bars (proxy)', grade: 'NO EDGE', grade_reasons: ['not most neighbours>0'], trials: 11946559,
  development: {n: 2162, mean_net_pct: 0.176, t: 6.29, win_pct: 59.5, net_positive: tier !== 'NO_EDGE', later_window: {days: 342, mean: 0.15}},
  confirmation: {state: 'WAITING', n: 7, mean_net_pct: 0.358}, correction: {state: 'PASSES'}, risk: RISK, ...extra});
const family = (key, side, tier, net, positive) => ({key: `${key}|${side}|MODELLED`, kind: 'LIVE_FAMILY', rank: 3, tier, name: `${key} ${side}`, family: key, side, grade: 'NO EDGE',
  universe: 'F&O stocks and indexes', frame: '5-minute bars', vehicle: 'Option bought, modelled prices', trials: null,
  development: {n: 336, mean_net_rupees: net, mean_r: 0.19, t: 3.4, win_pct: 52, net_positive: positive, later_window: {n: 130, mean_net_rupees: 268}},
  confirmation: {state: 'WAITING', n: 2, mean_net_rupees: -6430}, correction: {state: 'NOT_RUN'}, risk: {...RISK, unit: 'R'}});
const WORKS = {state: 'OK', label: 'RESEARCH / PAPER / SIMULATED · NOT CERTIFIED. Stored results.', risk_basis: 'fixed risk of 0.5 % of equity per 1 R; 5000 paths', note: 'Several lines are variants.',
  tiers: [{code: 'PASSES', words: 'Passes every check'}, {code: 'CORRECTED', words: 'Passes the multiple-testing correction, confirming now'},
    {code: 'PROMISING', words: 'Promising'}, {code: 'DEV_ONLY', words: 'Positive in development (t of 2 or more), not confirmed yet'},
    {code: 'WITHIN_CHANCE', words: 'Positive but within chance'}, {code: 'NO_EDGE', words: 'No edge found so far'}],
  counts: {results: 5, rules: 4, positive_in_development: 3, positive_with_t_2_or_more: 3, confirmed_positive: 0, passes_correction: 1, passes_correction_and_confirmed: 0},
  rows: [rule('MY_LATE_DAY', 'CORRECTED'), family('TRIAL_NIFTY_ORB60', 'PE', 'DEV_ONLY', 529, true), rule('E_CHANCE', 'WITHIN_CHANCE'),
    rule('F_LOSING', 'NO_EDGE', {correction: {state: 'FAILS', words: 'below the search critical t'}}), family('INTRADAY_44EMA_PULLBACK', 'CE', 'NO_EDGE', -670, false)],
  used: [{key: 'TRIAL_NIFTY_ORB60|PE|MODELLED', verdict: 'Made money after costs on its development record', n: 336, mean_net_rupees: 529, mean_r: 0.19, confirmation: 'WAITING', confirmation_n: 2, grade: 'NO EDGE'},
    {key: 'INTRADAY_44EMA_PULLBACK|CE|MODELLED', verdict: 'Lost money after costs on its development record', n: 10420, mean_net_rupees: -670, mean_r: -0.21, confirmation: 'NEGATIVE', confirmation_n: 187, grade: 'NO EDGE'}]};
const READ = {tab: 'works', works: WORKS, parts: {works: {state: 'OK'}}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();
// the face holds the plain lines; the full record (groups, edge search, lists) opens from the card's more (owner 9 Dec 2026: summary first)
const render = card => text(renderToStaticMarkup(<>{card.body}{card.full}</>));

describe('T-4333 What works so far', () => {
  it('groups the working results in the server tiers, best first, and keeps the rest as other scenarios', () => {
    const m = worksModel(READ);
    expect(m.state).toBe('ok');
    expect(m.groups.map(g => g.code)).toEqual(['CORRECTED', 'DEV_ONLY']);
    expect(TIER_ORDER).toEqual(['PASSES', 'CORRECTED', 'PROMISING', 'DEV_ONLY']);
    expect(m.other.map(r => r.tier)).toEqual(['WITHIN_CHANCE', 'NO_EDGE', 'NO_EDGE']);
  });

  it('says exactly how many pass each check and that none passes every check', () => {
    const m = worksModel(READ);
    expect(m.lines.join(' ')).toContain('5 results tested after costs (4 rules and idea types)');
    expect(m.lines.join(' ')).toContain('3 are positive in development');
    expect(m.lines.join(' ')).toContain('0 confirmed positive on a later record of 30 or more results; 1 pass the multiple-testing correction');
    expect(m.lines).toContain('None passes every check yet.');
    const card = worksCard({data: READ});
    expect(card.title).toBe('What works so far');
    expect(text(renderToStaticMarkup(card.chip))).toBe('None passes every check');
    expect(card.urgency).toBe('watch');
  });

  it('answers which of our strategies gave good results, good and bad, from their own record', () => {
    const html = render(worksCard({data: READ}));
    expect(html).toContain('Which of our strategies gave good results');
    expect(html).toContain('Made money after costs on its development record');
    expect(html).toContain('Lost money after costs on its development record');
    expect(html).toContain('2 results');
  });

  it('shows the grade chip, the net after costs and the confirming record, and the risk figures in plain words', () => {
    const m = worksModel(READ);
    const top = m.groups[0].rows[0];
    expect(top.net).toContain('0.176');
    expect(top.grade).toBe('No edge yet');
    expect(top.confirm).toBe('Waiting for 30 results (7 results, +0.36 % a trade)');
    expect(top.risk.kelly).toContain('full 27%, half 13%, quarter 7%');
    expect(top.risk.kelly).toContain('full Kelly overbets');
    expect(top.risk.loss).toContain('0.0% chance of a loss over 250 trades');
    expect(top.risk.drawdown).toContain('5,000 simulated paths');
    expect(top.risk.doubling).toContain('doubling after a loss: 21% chance of a half-capital fall against 0% with fixed risk');
    expect(top.risk.r2).toContain('0.97 cumulative result vs trade count');
    expect(top.risk.avgR).toContain('units of its average loss (no stop kept)');
    const orb = m.groups[1].rows[0];
    expect(orb.net).toContain('529');
    expect(orb.risk.avgR).toContain('R (its own stop)');
  });

  it('splits the one "No edge" word into what it means, keeping the library grade beside it', () => {
    const read = {...READ, works: {...WORKS, rows: WORKS.rows.map((r, i) => i === 0 ? {...r, state: {code: 'NO_NEIGHBOURS', words: 'Cannot be graded: no neighbour readings declared', checks: []}}
      : i === 3 ? {...r, state: {code: 'LOSES', words: 'Tested: loses money', checks: []}} : r)}};
    const m = worksModel(read);
    const top = m.groups[0].rows[0];
    expect(top.grade).toBe('Cannot be graded: no neighbour readings declared');
    expect(top.tone).toBe('watch');
    expect(top.libraryGrade).toBe('No edge yet');
    expect(m.other.find(r => r.key.startsWith('F_LOSING')).grade).toBe('Tested: loses money');
    expect(render(worksCard({data: read}))).toContain('Cannot be graded: no neighbour readings declared');
  });

  it('shows no internal code on screen', () => {
    const all = render(worksCard({data: READ})) + render(otherScenariosCard({data: READ}));
    expect(all).not.toMatch(/\bTREND_UP\b|\bTREND_DOWN\b|\bRANGE\b|\bNOT_RUN\b|\bWITHIN_CHANCE\b|\bDEV_ONLY\b|\bINTRADAY_44EMA_PULLBACK\b|\bTRIAL_NIFTY_ORB60\b/);
    expect(plainLine('day · long · TREND_UP')).toBe('day · long · market trending up');
    expect(plainLine('signal')).toBe('');
  });

  it('keeps the positive but within-chance and the losing results in the other scenarios card, searchable', () => {
    const card = otherScenariosCard({data: READ});
    expect(card.id).toBe('other-scenarios');
    expect(card.count).toBe(3);
    const m = worksModel(READ);
    expect(filterWorks(m.other, 'f_losing')).toHaveLength(1);
    expect(filterWorks(m.other, 'zzz')).toHaveLength(0);
    expect(text(renderToStaticMarkup(card.chip))).toBe('Research');
  });

  it('states a part still being built, an unreadable one and a read error, never an empty list', () => {
    const building = worksCard({data: {tab: 'works', works: null, parts: {works: {state: 'BUILDING'}}}});
    expect(render(building)).toContain('Being built');
    const na = worksCard({data: {tab: 'works', works: null, parts: {works: {state: 'UNAVAILABLE', reason: 'no replay data root'}}}});
    expect(na.state).toBe('na');
    expect(na.reason).toContain('no replay data root');
    expect(worksCard({isError: true, error: {message: 'the service answered HTTP 500'}}).reason).toContain('HTTP 500');
    expect(worksCard({isPending: true}).body).toBeTruthy();
    expect(otherScenariosCard({isPending: true})).toBeNull();
    const none = worksCard({data: {...READ, works: {...WORKS, state: 'UNAVAILABLE', sources: {research_rules: {reason: 'the research rule library is not stored yet'}}}}});
    expect(none.reason).toContain('not stored yet');
  });

  it('comes first on Research › Results and is left out when the read is not given', () => {
    const mine = {data: {my_strategies: {line: '', strategies: []}, switch_list: []}};
    const research = {data: {state: 'OK', rules: []}};
    const families = {data: {families: {rows: [], untested: []}, run: {backtest: {}}}};
    const withWorks = resultsCards({families, mine, research, lane: {body: null}, works: {data: READ}});
    expect(withWorks.cards[0].id).toBe('what-works');
    expect(withWorks.cards.map(c => c.id)).toContain('other-scenarios');
    const without = resultsCards({families, mine, research, lane: {body: null}});
    expect(without.cards.map(c => c.id)).not.toContain('what-works');
  });
});
