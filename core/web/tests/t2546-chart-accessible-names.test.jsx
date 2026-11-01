import {describe,it,expect} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import ChartSwitch from '../components/chart/ChartSwitch';
import {ContractLink} from '../components/chart/quick-view-context';
import {configContext} from './support/config-context';
describe('Charts accessible controls',()=>{
  it('names chart controls and hides decorative indicator swatches',()=>{
    const {schedule,calendar,staleSeconds}=configContext();
    const html=render(<ChartSwitch config={{schedule,calendar,staleSeconds,rules:{}}} />);
    const buttons=[...html.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)];
    expect(buttons.length).toBeGreaterThan(5);
    for(const [,attrs,body] of buttons)expect(attrs.match(/aria-label="[^"]+"/)||body.replace(/<[^>]*>/g,'').trim()).toBeTruthy();
    expect(html).toMatch(/<input[^>]*aria-label="Search stocks or options"/);
    const swatches=[...html.matchAll(/<i\b[^>]*class="[^"]*swatch[^>]*>/g)];
    expect(swatches.length).toBeGreaterThan(0);
    for(const [tag] of swatches)expect(tag).toContain('aria-hidden="true"');
  });
  it('names an icon-only quick view opener with its contract',()=>{
    const html=render(<ContractLink contract={{symbol:'INFY',exchange:'NSE'}}><span aria-hidden="true">↗</span></ContractLink>);
    expect(html).toContain('aria-label="Open INFY quick view"');
  });
});
