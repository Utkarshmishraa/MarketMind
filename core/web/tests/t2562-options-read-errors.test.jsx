import {describe,it,expect,vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {optionsScreen,OptionReadError} from '../components/market-insight/InsightScreen';
import {SCREEN_DATA,FIXTURE_RENDERERS} from './market-insight-screen-fixtures';
import * as F from './market-insight-fixtures';
const build=data=>optionsScreen({symbol:'NIFTY',symbols:['NIFTY'],pair:'NIFTY_BANKNIFTY',q:'q1',ui:{tour:0},now:F.NOW,actions:{openDrawer:()=>{}},renderers:FIXTURE_RENDERERS,data});
describe('Options failed card reads',()=>{
  for(const [key,ids] of [['oi',['ladder','means']],['atm',['change','signals']],['chain',['liquidity']],['config',['find']],['catalogue',['find']]]) {
    it(`shows plain failure and Retry for ${key}`,()=>{
      const reload=vi.fn(),data={...SCREEN_DATA,[key]:{...SCREEN_DATA[key],error:'HTTP 503 InternalServerException {bad:true}',at:F.NOW,reload}};
      for(const id of ids){
        const card=build(data).cards.find(c=>c.id===id),html=render(card.body);
        expect(html).toContain('data-ui="error-state"');expect(html).toContain('Retry');
        expect(html).not.toMatch(/HTTP|Exception|bad:true/);
      }
      const component=OptionReadError({read:data[key],what:'option facts'});
      component.props.action.props.onClick();expect(reload).toHaveBeenCalledTimes(1);
      expect(render(component)).toContain(data[key].data?'Last good data:':'No successful read');
    });
  }
  it('covers a first read failure without claiming last-good data',()=>{
    const read={data:null,error:'HTTP 503',reload:vi.fn(),at:F.NOW};
    const card=build({...SCREEN_DATA,oi:read}).cards.find(c=>c.id==='ladder');
    const html=render(card.body);expect(html).toContain('No successful read is available yet.');expect(html).not.toContain('Last good data:');
  });
});
