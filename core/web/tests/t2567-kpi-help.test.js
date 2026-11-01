// T-2567..T-2572 (owner 31 Oct): every KPI tile's (?) text on Dashboard, Desk, Trades (Today, History, Holdings),
// Options, Charts and News says in plain words what the number is and where it comes from, then what to do when it is
// amber or red; at most two sentences; no codes (the banned words of tests/support/plain-words-guard.ts, no served
// ALL-CAPS code, no file name, field name, route or ticket id). Each page keeps its texts in ONE place (its KPI module's
// *_KPI_HELP) and every tile reads its text from there; no two tiles of a page share a text.
// Fails on the old code: tiles had no help or jargon ("Put-call ratio (PCR) ... ATM ±20"), no help map existed, and no
// text said what amber or red means. Every strip is built for an empty read (it always shows every tile), fixed clock.
import {describe, expect, it} from 'vitest';
import {BANNED_CASED, CAPS_CODE, CAPS_OK} from './support/plain-words-guard';

const NOW = Date.parse('2026-10-30T10:00:00+05:30');
const sentences = t => t.split(/(?<=[.!?])\s+(?=[A-Z])/).filter(Boolean);
/** what is wrong with one help text, or [] */
function problems(text) {
  if (typeof text !== 'string' || !text.trim()) return ['no help text'];
  const out = [];
  const n = sentences(text).length;
  if (n < 1 || n > 2) out.push(`${n} sentences`);
  if (text.length > 260) out.push(`${text.length} characters`);
  if (BANNED_CASED(text) || /\b(PCR|OI|ATM)\b/i.test(text)) out.push('banned word');
  const codes = (text.match(CAPS_CODE) || []).filter(w => !CAPS_OK.has(w) || ['ATM', 'PCR'].includes(w));
  if (codes.length) out.push(`code ${codes.join(',')}`);
  if (/\b[\w-]+\.(ya?ml|json|py|jsx?|tsx?)\b|_|\bGET\b|\/api\/|\b[DTR]-\d{3,}\b/.test(text)) out.push('file, field, route or ticket');
  if (!/\bfrom\b|as Kite reports/.test(text)) out.push('no source');
  if (!/\b(red|amber)\b/i.test(text)) out.push('says nothing about amber or red');
  return out;
}

async function strips() {
  const {dashboardKpis, DASHBOARD_KPI_HELP} = await import('../components/dashboard/template.js');
  const {deskKpis, DESK_KPI_HELP} = await import('../components/desk/desk-kpis.js');
  const {tradesKpis, historyKpis, TRADES_KPI_HELP} = await import('../components/personal/trades-kpis.jsx');
  const {holdingsKpis, HOLDINGS_KPI_HELP} = await import('../components/portfolio/holdings-template.jsx');
  const {optionsKpis, OPTIONS_KPI_HELP} = await import('../components/market-insight/options-model.js');
  const {chartKpis, CHART_KPI_HELP} = await import('../components/chart/chart-kpis.js');
  const {newsKpis, NEWS_KPI_HELP} = await import('../components/ai/news/news-screens.ts');
  const lanes = {open: [], carried: [], closedToday: [], earlier: []};
  return {
    'T-2567 Dashboard': {help: DASHBOARD_KPI_HELP, tiles: [dashboardKpis({})]},
    'T-2568 Desk': {help: DESK_KPI_HELP, tiles: [deskKpis({lanes: []}, {}, NOW)]},
    'T-2569 Trades': {help: TRADES_KPI_HELP, tiles: [tradesKpis({day: null, strip: null, lanes: null, ctx: {}, riskDay: null, loading: true}),
      historyKpis({lanes, ctx: {}, range: {from: '2026-10-26', to: '2026-10-30'}, loading: false})]},
    'T-2569 Holdings': {help: HOLDINGS_KPI_HELP, tiles: [holdingsKpis({})]},
    'T-2570 Options': {help: OPTIONS_KPI_HELP, tiles: [optionsKpis({symbol: 'NIFTY', oiQuery: {}})]},
    'T-2571 Charts': {help: CHART_KPI_HELP, tiles: [chartKpis({d: {}, view: {}, staleSeconds: 60}), chartKpis({d: {}, view: {}, staleSeconds: 60, loading: true})]},
    'T-2572 News': {help: NEWS_KPI_HELP, tiles: [newsKpis([], {stories: [], view: {mine: [], watch: [], market: []}, failed: true, now: NOW}),
      newsKpis([], {stories: [], view: {mine: [], watch: [], market: []}, now: NOW})]},
  };
}

describe('T-2567..T-2572 KPI tile (?) texts', () => {
  it('every page keeps one help text per tile, read from its one KPI help map, none shared by two tiles', async () => {
    const pages = await strips();
    for (const [page, {help, tiles}] of Object.entries(pages)) {
      const ids = [...new Set(tiles.flat().map(k => k.id))];
      expect(Object.keys(help).sort(), page).toEqual([...ids].sort());
      for (const k of tiles.flat()) expect(k.help, `${page} ${k.id}`).toBe(help[k.id]);
      const texts = Object.values(help);
      expect(new Set(texts).size, `${page} duplicates`).toBe(texts.length);
    }
  });

  it('every text says what the number is and where it comes from, and what amber or red means, in at most two plain sentences', async () => {
    const pages = await strips();
    const bad = {};
    for (const [page, {help}] of Object.entries(pages)) {
      for (const [id, text] of Object.entries(help)) {
        const p = problems(text);
        if (p.length) bad[`${page} ${id}`] = p;
      }
    }
    expect(bad).toEqual({});
  });

  it('the checker catches the old kinds of help (so it cannot pass by checking nothing)', () => {
    expect(problems(undefined)).toContain('no help text');
    expect(problems('Put-call ratio (PCR) over the ATM ±20 window, from the chain. Red means low.')).toContain('banned word');
    expect(problems('Open trades, from personal/positions gross_since_entry. Red means a loss.')).toContain('file, field, route or ticket');
    expect(problems('Idea alerts that reached you today, from the ideas service.')).toContain('says nothing about amber or red');
    expect(problems('One. Two. Three red, from here.')).toContain('3 sentences');
  });
});
