import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import type {CardPlan} from '../components/ai/news/news-screens';
import {toCard} from '../components/ai/news/NewsBoard';
import {EmptySessionContext} from '../components/ui/EmptyState';
describe('News empty cards',()=>{
  const cases: Array<[CardPlan['id'],Partial<CardPlan>]> = [['none',{}],['mine',{rows:[]}],['market',{stories:[]}],['yours',{line:'No story shown names a stock you hold, trade, watch or have an idea on.'}]];
  for(const [id,extra] of cases){
    it(`explains missing ${id} rows using shared session words`,()=>{
      const card=toCard({id,title:'News',urgency:'info',...extra},Date.parse('2026-10-31T12:00:00+05:30'));
      const html=render(<EmptySessionContext.Provider value={{mode:'CLOSED',trading_day:false}}>{card.body}</EmptySessionContext.Provider>);
      expect(html).toContain('data-testid="empty-state"');
      expect(html).toMatch(/Stories appear|Matching stories appear/);
      expect(html).toContain('Market closed');
    });
  }
});
