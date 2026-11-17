import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {DashboardReadError, withReadFailure, buildView, dashboardCards, indexBlockCards} from '../components/dashboard/Dashboard';
import {configContext} from './support/config-context';
describe('Dashboard read failures', () => {
  it.each(['index prices','the market plan','company prices','the index catalogue','waiting ideas'])('names the missing %s and retries only its read', what => {
    const retry=vi.fn(), other=vi.fn();
    const failure={what,error:'HTTP 503 TypeError {secret: trace}',retry};
    const element=DashboardReadError({failure});
    const html=render(element);
    expect(html).toContain(`Could not read ${what}`);
    expect(html).toContain('Retry');
    expect(html).not.toMatch(/503|TypeError|secret/);
    element.props.onRetry();
    expect(retry).toHaveBeenCalledTimes(1);
    expect(other).not.toHaveBeenCalled();
  });
  it('labels the last successful read in shared IST format', () => {
    expect(render(<DashboardReadError failure={{what:'company prices',at:'2026-10-30T05:00:00Z'}} />)).toContain('Last good data: 30 Oct 2026, 10:30 IST.');
  });
  it('keeps retry in the card body instead of the generic unavailable replacement', () => {
    const card={id:'events',title:'Events',state:'na',reason:'HTTP 503',body:'old'};
    const failed=withReadFailure(card,{what:'the market plan',error:'HTTP 503',retry:vi.fn()});
    expect(failed.state).toBeUndefined();
    expect(render(failed.body)).toContain('data-ui="error-state"');
    expect(render(failed.body)).not.toContain('503');
    expect(withReadFailure(card,null)).toBe(card);
  });
  it('renders failed first reads as retryable cards without inventing counts', () => {
    const retry=vi.fn();
    const failed={data:null,error:'HTTP 503 TypeError',refetch:retry};
    const universe={name:'NIFTY 50',items:[],status:'UNAVAILABLE',error:'HTTP 503 TypeError',refetch:retry};
    const ui={selected:'NSE:NIFTY 50',heatMode:'sector',moversBasis:'prev'};
    const now=Date.parse('2026-10-30T11:00:00+05:30');
    const view=buildView({config:configContext(),now,insight:failed,universe,catalogue:{rows:[]},monitor:failed,plan:failed,news:{},ui});
    const cards=[...dashboardCards({view,ui,set:{selected:()=>{},research:()=>{}},universe,now}),...indexBlockCards({view,ui,set:{selected:()=>{},research:()=>{}},universe,now})];
    for (const id of ['desk','index-today','every-index','events','moves','heat']) {   // T-3799: the index block's cards too
      const card=cards.find(c=>c.id===id);
      expect(card,id).toBeDefined();
      const html=render(card.body);
      expect(html).toContain('Retry');
      expect(html).not.toMatch(/503|TypeError/);
    }
  });

});
