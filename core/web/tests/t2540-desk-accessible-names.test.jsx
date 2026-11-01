import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import DeskCase from '../components/desk/DeskCase';
import StepActions from '../components/desk/StepActions';
import ReviewBlocks from '../components/desk/ReviewBlocks';
vi.mock('../components/desk/DeskChart',async () => ({...await vi.importActual('../components/desk/DeskChart'),hasChart:()=>false,useDeskChartOpen:()=>()=>{}}));
const check=html=>{
  const controls=[...html.matchAll(/<(button|a)\b([^>]*)>([\s\S]*?)<\/\1>/g)];
  expect(controls.length).toBeGreaterThan(0);
  for (const m of controls) expect(Boolean(m[2].match(/aria-label="[^"]+"/) || /[a-zA-Z]/.test(m[3].replace(/<[^>]+>/g,''))),m[0]).toBe(true);
};
describe('Desk controls have plain names',()=>{
  it('names the numeric more-warnings control',()=>{
    const html=render(<DeskCase row={{key:'fixture',test:true}} head={{name:'Example',age:{state:'ok'},status:{text:'Watch'},warnings:[],more:[{text:'One'},{text:'Two'}],cells:[]}} steps={[]} actions={{}} />);
    check(html);
    expect(html).toContain('aria-label="Show 2 more warnings"');
  });
  it('keeps all step actions named when optional labels are absent',()=>{
    check(render(<StepActions row={{key:'fixture',alerts:[]}} step={{id:'decision',actions:['approve','reject','ack','snooze','open-idea','took','skip'].map(id=>({id}))}} actions={{feedback:new Map()}} />));
  });
  it('names links and review actions without optional cell text',()=>{
    check(render(<ReviewBlocks blocks={[{t:'table',headers:['Action'],rows:[[{href:'/orchestrator'}],[{select:'fixture'}],[{open:'fixture'}]]}]} />));
  });
});
