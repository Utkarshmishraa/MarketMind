import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import Performance from '../components/personal/Performance';
import {HoldingsTable} from '../components/portfolio/PortfolioPage';
const check=html=>{
  const controls=[...html.matchAll(/<(button|a)\b([^>]*)>([\s\S]*?)<\/\1>/g)];
  expect(controls.length).toBeGreaterThan(0);
  for(const m of controls) expect(Boolean(m[2].match(/aria-label="[^"]+"/) || /[a-zA-Z0-9]/.test(m[3].replace(/<[^>]+>/g,''))),m[0]).toBe(true);
};
describe('Trades controls have meaningful names',()=>{
  it('distinguishes the two chart controls when both charts are closed',()=>{
    const html=render(<Performance data={{overview:{},equity:[],calendar:[],period:{from:'2026-10-01',to:'2026-10-31'}}} period="month" initialCharts={{equity:false,buckets:false}} />);
    check(html);
    expect(html).toContain('aria-label="Open equity and drawdown chart"');
    expect(html).toContain('aria-label="Open trade result buckets chart"');
  });
  it('names holdings analysis and removal controls for their stock',()=>{
    const html=render(<HoldingsTable rows={[{id:'fixture',instrument:'SBIN',qty:1,avgCost:100,ltp:100,dayChg:0}]} sortBy="instrument" sortDir="asc" onSort={()=>{}} onAnalyse={()=>{}} onDelete={()=>{}} />);
    check(html);
    expect(html).toContain('aria-label="Remove SBIN from this tracker"');
  });
});
