// T-3994 (live 17 Nov 2026, click audit of the Option chain page): raw index and contract codes on screen ('Option
// tables · BANKNIFTY', 'MIDCPNIFTY strike OI', 'BANKNIFTY price', 'Contract SENSEX26N1982700CE · 5m', the Smart OI
// index list 'NIFTY BANKNIFTY ... SENSEX50'). Every index heading on the page now goes through the one display-name
// list (lib/indices indexName) and a contract is named by index, strike and side (its code only in the tooltip).
// Fails on the old code: each view drew the code. Mocked data (the shared fixtures), fixed clock; visible text only.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView} from '../components/market-insight/InsightScreen.jsx';
import {OiSymbolBlock} from '../components/market-insight/OiAnalyticsTab.jsx';
import {OptionChartView} from '../components/market-insight/OptionChartTab.jsx';
import {ConfluenceView} from '../components/market-insight/OptionConfluenceTab.jsx';
import {SmartOiView} from '../components/market-insight/SmartOiTab.jsx';
import {StrikeLabView} from '../components/market-insight/StrikeLabTab.jsx';
import {indexName} from '../lib/indices';
import * as F from './market-insight-fixtures.js';

const noop = () => {};
const base = {session: F.OPEN, now: F.NOW};
// what a reader sees: the text between tags (attributes such as data-index and title are not on screen)
const seen = html => html.replace(/<option[^>]*value="[^"]*"/g, '<option').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const R = el => seen(renderWithQuery(el));
const CODES = /\b(BANKNIFTY|FINNIFTY|MIDCPNIFTY|NIFTYNXT50|NIFTYFPI|SENSEX50)\b|\b[A-Z]+\d{2}[A-Z0-9]{1,3}\d{3,6}(CE|PE)\b/;
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const swap = (body, from, to) => JSON.parse(JSON.stringify(body).replaceAll(`"${from}"`, `"${to}"`));

describe('Option chain: one display name per index, contracts in words', () => {
  it('the Option tables heading names the index by its display name', () => {
    const page = R(<InsightScreenView symbol="BANKNIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} now={F.NOW}
      renderers={FIXTURE_RENDERERS} staleAfter={F.CONTEXT_CONFIG.stale_after_seconds} ui={UI} data={SCREEN_DATA} placed
      actions={new Proxy({}, {get: () => noop})} />);
    expect(page).toContain(`Option tables · ${indexName('BANKNIFTY')}`);
    expect(page).not.toMatch(/Option tables · BANKNIFTY/);
  });

  it('the positions charts, confluence, option chart, Smart OI and the strike lab never show a raw code', () => {
    const views = {
      oi: R(<OiSymbolBlock symbol="MIDCPNIFTY" data={swap(F.OI, 'NIFTY', 'MIDCPNIFTY')} loading={false} {...base} />),
      confluence: R(<ConfluenceView symbol="BANKNIFTY" range={2} filter="ALL" data={swap(F.CONFLUENCE, 'NIFTY', 'BANKNIFTY')} loading={false}
        setSymbol={noop} setRange={noop} setFilter={noop} {...base} />),
      chart: R(<OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
        active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={F.q(F.ATM)} {...base} />),
      smartOi: R(<SmartOiView symbol="BANKNIFTY" setSymbol={noop} interval={5} setInterval={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']}
        date="2026-10-07" setDate={noop} range="ALL" setRange={noop} data={F.SMART_OI} loading={false} reload={noop} {...base} />),
      lab: R(<StrikeLabView symbols={['BANKNIFTY', 'FINNIFTY']} mode="LIVE" setMode={noop} range={5} setRange={noop} filter="ALL" setFilter={noop}
        dates={['2026-10-07']} date="2026-10-07" setDate={noop} cols={[{live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE)}, {live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE)}]}
        idx={0} setIdx={noop} playing={false} setPlaying={noop} isOpen {...base} />),
    };
    for (const [id, text] of Object.entries(views)) expect([id, text.match(CODES)?.[0] || null]).toEqual([id, null]);
    expect(views.oi).toContain(`${indexName('MIDCPNIFTY')} strike OI`);
    expect(views.confluence).toContain(`${indexName('BANKNIFTY')} price`);
    expect(views.chart).toMatch(new RegExp(`${indexName('NIFTY')} 25,?000 CE · 5-minute candles`));
    expect(views.smartOi).toContain(indexName('SENSEX50'));   // the index list in words
  });
});
