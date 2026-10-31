import {describe,it,expect} from 'vitest';
import {mergeStories,sortStoriesByPublication} from '../lib/market-display';
describe('news presentation',()=>{
  it('orders news by publication time and leaves undated items at the end in stable order',()=>{
    const rows=[{id:'old',publishedAt:'2026-10-08T09:00:00Z'},{id:'unknown-a'},
      {id:'new',publishedAt:'2026-10-09T09:00:00Z'},{id:'unknown-b',publishedAt:'not-a-date'}];
    expect(sortStoriesByPublication(rows).map(row=>row.id)).toEqual(['new','old','unknown-a','unknown-b']);
  });
});
it('deduplicates pinned/feed stories by source URL and retains later pages',()=>{
  const old=[{id:'one',url:'https://publisher.test/a',title:'old'},{id:'two',url:'https://publisher.test/b'}];
  const result=mergeStories(old,[{id:'new-one',url:'https://publisher.test/a#fragment',title:'updated'}]);
  expect(result).toHaveLength(2);expect(result[0].title).toBe('updated');expect(result[1].id).toBe('two');
});
