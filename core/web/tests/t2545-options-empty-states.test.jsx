import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {EmptySessionContext} from '../components/ui/EmptyState';
import {optionsScreen} from '../components/market-insight/InsightScreen';
import OiLadder from '../components/market-insight/OiLadder';
import {SCREEN_DATA,FIXTURE_RENDERERS} from './market-insight-screen-fixtures';
import * as F from './market-insight-fixtures';
const noop=()=>{};
const R=node=>render(<EmptySessionContext.Provider value={{mode:'CLOSED',trading_day:false,as_of:'2026-10-31T11:00:00+05:30'}}>{node}</EmptySessionContext.Provider>);
const screen=()=>optionsScreen({symbol:'NIFTY',symbols:['NIFTY'],pair:'NIFTY_BANKNIFTY',q:'q2',strike:null,ui:{tour:0},now:F.NOW,actions:new Proxy({},{get:()=>noop}),renderers:FIXTURE_RENDERERS,data:{...SCREEN_DATA,atm:F.q({data:[]})}});
describe('Options empty cards',()=>{
  it('explains missing near-price rows and change facts without a list of dashes',()=>{
    const {cards}=screen();
    for(const id of ['signals','change']) {
      const html=R(cards.find(c=>c.id===id).body);
      expect(html,id).toContain('data-testid="empty-state"');
      expect(html,id).toContain('when the selected index');
    }
  });
  it('explains an empty strike snapshot with shared off-market wording',()=>{
    const ctx={symbol:'NIFTY',data:{oi:F.q({success:true,strike_comparison:[]})},frozen:{frozen:false},session:F.CLOSED,now:F.NOW,baselineText:'previous snapshot'};
    const html=R(<OiLadder ctx={ctx} />);
    expect(html).toContain('data-testid="empty-state"');
    expect(html).toContain('Strike rows appear when');
    expect(html).toContain('Market closed');
  });
});
