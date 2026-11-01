import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {PageAbout} from '../components/CardGuide';
const pages={
'/dashboard':['Ideas on the Desk','NIFTY plan','Heatmap','Evening recap'],
'/orchestrator':['Decision','Size','Against the plan','Option strike context'],
'/personal-trades':['Needs you','Selected trade','Results by idea type','Journal and evening notes'],
'/portfolio':['Needs a look','Keep an eye on','Concentration'],
'/market-insight':['Positions by strike','Near-price signals','Find a contract','Expected move by expiry'],
'/chart':['Trade levels','Chart high-low','Past ideas on this symbol','Open in Trades'],
'/news':['Your trades and holdings','Watchlist and ideas','Market-wide','Other stocks'],
'/system':['Needs fixing','Trading readiness','Automation','Data collection'],
};
describe('Current page help',()=>{
  for(const [pathname,names] of Object.entries(pages))it(`describes current ${pathname} cards`,()=>{
    const html=render(<PageAbout pathname={pathname} />);
    for(const name of names)expect(html).toContain(name);
    expect(html).not.toMatch(/Active trades first|approval queue|My trades lane|System Checks|NIFTY today.*Price/);
  });
});
