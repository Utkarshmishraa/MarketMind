import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {PageAbout} from '../components/CardGuide';
const pages={
'/dashboard':['Ideas on the Desk','NIFTY plan','Heatmap','Evening recap'],
'/orchestrator':['Act now','Watch','Info','price now','NIFTY and BANK NIFTY'],
'/personal-trades':['Your trades','Last 30 days','Evening notes','Check against Kite'],   // T-3271: the rebuilt Trades cards
'/portfolio':['Needs a look','Keep an eye on','Concentration'],
'/market-insight':['Positions by strike','Near-price signals','Find a contract','Straddle premium · nearest strike'],
'/chart':['Trade levels','Chart high-low','Past ideas on this symbol','Open in Trades'],
'/news':['Your trades and holdings','Today’s ideas','Market-wide','Other stocks'],
'/system':['Needs fixing','Trading readiness','Automation','Data collection'],
};
describe('Current page help',()=>{
  for(const [pathname,names] of Object.entries(pages))it(`describes current ${pathname} cards`,()=>{
    const html=render(<PageAbout pathname={pathname} />);
    for(const name of names)expect(html).toContain(name);
    expect(html).not.toMatch(/Active trades first|approval queue|My trades lane|System Checks|NIFTY today.*Price/);
  });
});
