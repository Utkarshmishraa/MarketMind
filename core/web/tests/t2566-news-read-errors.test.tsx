import {describe,it,expect,vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {toCard,NewsReadError,NewsToolbar} from '../components/ai/news/NewsBoard';
const NOW=Date.parse('2026-10-31T12:00:00+05:30');
describe('News failed reads',()=>{
  for(const id of ['none','mine','watch','yours','other','market'] as const)it(`renders a plain ${id} card failure and read-specific Retry`,()=>{
    const retry=vi.fn(),unrelated=vi.fn(),failure={id:'feed',what:'news stories',hasData:true,at:NOW,retry};
    const card=toCard({id,title:'News',urgency:'info',state:'na',line:'HTTP 503 InternalServerException'},NOW,[failure]);
    const html=render(card.body);
    expect(card.state).toBeUndefined();expect(html).toContain('Could not read news stories');
    expect(html).toContain('Last good data:');expect(html).toContain('Retry');expect(html).not.toMatch(/HTTP|Exception/);
    const component=NewsReadError({failure});component.props.action.props.onClick();
    expect(retry).toHaveBeenCalledTimes(1);expect(unrelated).not.toHaveBeenCalled();
  });
  it('does not invent last-good time on first failure',()=>{
    expect(render(<NewsReadError failure={{id:'first',what:'news stories',hasData:false,at:NOW,retry:vi.fn()}} />)).not.toContain('Last good data:');
  });
  it('keeps refresh internals off the toolbar and wires its Retry to refresh only',()=>{
    const retry=vi.fn(),noop=()=>{};
    const toolbar=NewsToolbar({windowHours:72,onWindow:noop,search:'',onSearch:noop,linkedOnly:false,onLinked:noop,count:'',onRefresh:retry,refreshing:false,refreshDisabled:false,onMore:noop,moreLabel:'Load more',moreDisabled:false,error:'HTTP 503 InternalServerException'});
    const html=render(toolbar);expect(html).not.toMatch(/HTTP|Exception/);expect(html).toContain('Could not refresh news sources');
    const error=toolbar.props.children.at(-1);error.props.action.props.onClick();expect(retry).toHaveBeenCalledTimes(1);
  });
});
