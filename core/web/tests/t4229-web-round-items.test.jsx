// T-4229 (live 19 Nov 2026, post-release check 3), the web items: the same strike for the most puts and the most calls is
// said once; the AI page's 'Nothing yet' line is a card, not a loose line; the Charts caption keeps a readable width at
// 375 px; the lane check's failure says where the rest of the triggers went. (The Home card list by chip is
// t4056-choice-stable.test.jsx.) SIMULATED fixtures, fixed clock; behaviour and visible words, never pixels.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {renderToStaticMarkup} from 'react-dom/server';
import {renderWithQuery} from './support/render-query';
import {checkNow} from '../components/market-insight/check-now.js';
import {crowdingWords} from '../components/market-insight/options-model.js';
import {OiSymbolBlock} from '../components/market-insight/OiAnalyticsTab.jsx';
import {optionLaneModel} from '../components/backtesting/option-lane.js';
import CardGrid from '../components/ui/CardGrid';
import * as F from './market-insight-fixtures.js';

const read = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const seen = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const row = (strike, ce, pe) => ({strike, ce_oi: ce, pe_oi: pe, ce_ltp: 40, pe_ltp: 30});
// NIFTY FPI 150-like: the most puts and the most calls are at the same strike
const SAME = {...F.OI, symbol: 'NIFTYFPI', atm_strike: 1570, spot_price: 1568, pcr: 1.1, walls: {...F.OI.walls, support_strike: 1570, resistance_strike: 1570},
  strike_comparison: [row(1560, 100, 200), row(1570, 900, 800), row(1580, 100, 50)]};
const EXPIRY = {known: true, isExpiryDay: false, sessionsLeft: 5, todayOpen: true, label: 'Tue 13 Oct'};

describe('T-4229: one strike for the most puts and the most calls is said once', () => {
  it('What to check now: one level naming both', () => {
    const levels = checkNow({name: 'NIFTY FPI 150', oi: SAME, spot: 1568, expiry: EXPIRY}).lines.find(l => l.id === 'levels').text;
    expect(levels).toMatch(/^Watch 1,570 \(most calls and most puts, /);
    expect(levels.match(/1,570 \(most/g)).toHaveLength(1);   // old: '1,570 (most calls …) and 1,570 (most puts …)'
  });
  it('What this means and the positions card say it once', () => {
    const words = crowdingWords(SAME);
    expect(words.lead).toBe('Most put and most call positions are at the same strike, 1,570.');
    expect(words.more).not.toMatch(/most call positions at/);
    const text = seen(renderWithQuery(<OiSymbolBlock symbol="NIFTYFPI" data={SAME} loading={false} session={F.OPEN} now={F.NOW} />));
    expect(text).toContain('Most put and call positions at');
    expect(text).not.toMatch(/Most call positions at/);
  });
});

describe('T-4229: the AI page has no loose line outside a card', () => {
  it('the cards with nothing yet are gathered into a card, not a bare paragraph', () => {
    const html = renderToStaticMarkup(<CardGrid label="AI" cards={[{id: 'a', title: 'Local model', body: 'Ready'},
      {id: 'rounds', title: 'Training rounds', body: 'No rounds yet', empty: true}]} />);
    expect(html).toMatch(/<p class="ui-card ui-grid-empty" data-grid-empty="">Nothing yet: Training rounds</);
  });
});

describe('T-4229: the Charts caption keeps a readable width on a phone', () => {
  it('the caption row wraps before the caption narrows: it never has a zero flex basis', () => {
    const css = read('../components/chart/LiveChart.module.css');
    const rule = /\.readoutRow > \.legend \{([^}]*)\}/.exec(css)[1];
    expect(rule).not.toMatch(/flex:\s*1 1 0\b/);   // old: 23 px wide at 375 px, one letter a line
    expect(rule).toMatch(/min-width:\s*min\(100%,\s*\d+em\)/);
  });
});

describe('T-4229: the lane check failure says where the triggers went', () => {
  it('203 expected, 0 reached, 74 missed: the rest and what fails the check, in words', () => {
    const v = optionLaneModel({state: 'RAN', result: 'FAIL', expected: 203, reached: 0, missed: 74, refused: {LIQUIDITY: 100}, alerts_sent: 0,
      fail_reasons: ['74 expected trigger(s) neither reached nor refused by a check'], delay_s: {}});
    expect(v.result).toBe('Lane check failed');
    expect(v.resultTitle).toContain('0 of 203 expected triggers reached the lane as alerts');
    expect(v.resultTitle).toContain('and 29 ended another way (no quote tape, no eligible contract, or judged on the bars)');
    expect(v.resultTitle).toContain('74 were missed (neither alerted nor refused)');
    expect(v.resultTitle).toContain('Only a missed or late trigger');
  });
});
