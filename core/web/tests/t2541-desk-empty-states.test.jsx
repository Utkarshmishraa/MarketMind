import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {EmptySessionContext} from '../components/ui/EmptyState';
import {caseCards} from '../components/desk/deskCards';
import ReviewBlocks from '../components/desk/ReviewBlocks';
describe('Desk empty cards',()=>{
  it('explains an idea with no alerts using the shared off-market state',()=>{
    const cards=caseCards({key:'fixture',kind:'ended',alerts:[],src:{},test:true},{T:null,steps:[],test:true,isAcked:()=>false});
    const events=cards.find(c=>c.id==='events');
    const html=render(<EmptySessionContext.Provider value={{mode:'CLOSED',trading_day:false,as_of:'2026-10-31T11:00:00+05:30'}}>{events.body}</EmptySessionContext.Provider>);
    expect(html).toContain('data-testid="empty-state"');
    expect(html).toContain('No alerts on this idea yet.');
    expect(html).toContain('when this idea meets an alert condition');
    expect(html).toContain('Market closed');
  });
  it('gives empty review blocks a reason instead of a blank paragraph',()=>{
    const html=render(<ReviewBlocks blocks={[{t:'empty',text:''}]} />);
    expect(html).toContain('data-testid="empty-state"');
    expect(html).toContain('No recorded results');
    expect(html).toContain('selected session has recorded results');
  });
});
