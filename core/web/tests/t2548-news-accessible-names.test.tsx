import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {NewsToolbar} from '../components/ai/news/NewsBoard';
const noop=()=>{};
describe('News toolbar accessible names',()=>{
  it('names every input and retains a button name when the load-more label is empty',()=>{
    const html=render(<NewsToolbar windowHours={72} onWindow={noop} search="" onSearch={noop} linkedOnly={false} onLinked={noop} count="No stories" onRefresh={noop} refreshing={false} refreshDisabled={false} onMore={noop} moreLabel="" moreDisabled={false} error="" />);
    for(const [tag] of html.matchAll(/<(?:input|select)\b[^>]*>/g))expect(tag).toMatch(/aria-label="[^"]+"/);
    for(const [,attrs,body] of html.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g))expect(attrs.match(/aria-label="[^"]+"/)||body.replace(/<[^>]*>/g,'').trim()).toBeTruthy();
    expect(html).toContain('Load more stories');
  });
});
