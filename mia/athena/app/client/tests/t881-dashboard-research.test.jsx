import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import ResearchRail from '../components/dashboard/ResearchRail.jsx';
import KpiStrip from '../components/dashboard/KpiStrip.jsx';

// SIMULATED groups include a stale cash SELL row: it must not become bearish option research.
const stock = {symbol: 'SIMULATED_STOCK', segment: 'EQUITY', status: 'TRIGGERED', triggered_at: '2026-10-16T05:59:00Z', entry: 100, stop: 95, targets: [110]};
const call = {...stock, symbol: 'SIMULATED_CE', segment: 'FNO', horizon: 'OPTION'};
const put = {...call, symbol: 'SIMULATED_PE'};
const staleSell = {...stock, symbol: 'SIMULATED_OLD_SELL'};
const text = html => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
function kpis(data) {
  const details = [];
  const html = renderToStaticMarkup(<KpiStrip stats={{sectors: []}} universe={{name: 'SIMULATED'}} ideas={{data, error: ''}}
    health={{data: {}, error: ''}} insight={{data: null}} hover={{bind: node => { details.push(node); return {}; }}} />);
  return {body: text(html), tips: details.map(node => text(renderToStaticMarkup(node))).join(' ')};
}
describe('T-881 dashboard research follows Equity BUY-only', () => {
  it('has one stock column, with no cash sell slot or stale sell row', () => {
    const html = renderToStaticMarkup(<ResearchRail ideas={{data: {stocks: {buy: [stock], sell: [staleSell]}}, error: ''}}
      hover={{bind: () => ({})}} onScan={() => {}} scanning={false} />);
    expect(text(html)).toContain('Buy research');
    expect(text(html)).not.toContain('Sell research');
    expect(text(html)).not.toContain('SIMULATED_OLD_SELL');
    expect((html.match(/<h3/g) || []).length).toBe(1);
    expect(html).toContain('grid-template-columns:minmax(0, 1fr)');
  });
  it('counts all bullish stocks/calls and only bought puts, rather than the merged sell list or first six rows', () => {
    const result = kpis({stocks: {buy: Array(8).fill(stock), sell: [staleSell]}, fno: {calls: [call, call], puts: [put, put]},
      buy: Array(10).fill(stock), sell: [staleSell, put, put]});
    expect(result.body).toContain('10 bullish · 2 bearish');
    expect(result.tips).toContain('Bullish: stocks + bought calls 10');
    expect(result.tips).toContain('Bearish: bought puts 2');
    expect(result.tips).not.toContain('Sell (stocks + options)');
  });
  it('also excludes cash sells when only legacy merged arrays are available', () => {
    expect(kpis({buy: [stock, call], sell: [staleSell, put]}).body).toContain('2 bullish · 1 bearish');
  });
});
