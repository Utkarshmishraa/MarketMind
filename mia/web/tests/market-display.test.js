import {describe,it,expect} from 'vitest';
import {researchTiming,mergeStories,researchRows,researchCountText,sortStoriesByPublication} from '../lib/market-display';
describe('research presentation does not approve entries',()=>{
  const now=new Date('2026-10-02T06:00:00Z');
  it('never treats an old or untimed trigger as a buy-now',()=>{
    expect(researchTiming({status:'TRIGGERED'},null,now).label).toBe('UNTIMED · DO NOT CHASE');
    expect(researchTiming({status:'TRIGGERED'},'2026-10-01',now)).toMatchObject({stale:true,label:'UNTIMED · DO NOT CHASE'});
    // a real timestamp is shown, never called "untimed"; a fresh trigger carries no caveat
    expect(researchTiming({status:'TRIGGERED',entry_at:'2026-10-02T05:30:00Z'},null,now).label).toBe('TRIGGERED 2 Oct 11:00 IST · DO NOT CHASE');
    expect(researchTiming({status:'TRIGGERED',entry_at:'2026-10-01T05:30:00Z'},null,now).label).toBe('TRIGGERED 1 Oct 11:00 IST · DO NOT CHASE');
    expect(researchTiming({status:'TRIGGERED',entry_at:'2026-10-02T05:59:00Z'},null,now).label).toBe('TRIGGERED 2 Oct 11:29 IST');
  });
  it('watch is not entered; stop/partial profit is an exit review',()=>{
    expect(researchTiming({status:'APPROACHING',as_of:'2026-10-02T05:45:00Z'},null,now).label).toBe('APPROACHING · scan 2 Oct 11:15 IST · NOT ENTERED');
    expect(researchTiming({status:'WATCHLIST',entry_at:'2026-10-02T05:59:00Z'},null,now).label).toBe('WATCH · time unavailable · NOT ENTERED');
    expect(researchTiming({status:'TRIGGERED',as_of:'2026-10-02T05:59:00Z'},null,now).label).toBe('UNTIMED · DO NOT CHASE');
    expect(researchTiming({status:'STOP_HIT'},'2026-10-02',now).label).toBe('EXIT / REVIEW');
    expect(researchTiming({status:'TARGET_1_HIT'},'2026-10-02',now).label).toBe('EXIT / REVIEW');
  });
  it('rail heading says "6 of 10" when rows are cut, so it matches the strip count (rehearsal 9 Oct)',()=>{
    const ten={buy:Array.from({length:10},(_,i)=>({symbol:`S${i}`}))};
    expect(researchRows(ten,'buy')).toHaveLength(6);
    expect(researchCountText(ten,'buy')).toBe('6 of 10');
    expect(researchCountText({buy:[{symbol:'ONE'}]},'buy')).toBe('1');
    expect(researchCountText({},'sell','fno')).toBe('0');
  });
  it('does not create missing candidates to fill six slots',()=>expect(researchRows({buy:[{symbol:'ONE'}]},'buy')).toHaveLength(1));
  it('orders news by publication time and leaves undated items at the end in stable order',()=>{
    const rows=[{id:'old',publishedAt:'2026-10-08T09:00:00Z'},{id:'unknown-a'},
      {id:'new',publishedAt:'2026-10-09T09:00:00Z'},{id:'unknown-b',publishedAt:'not-a-date'}];
    expect(sortStoriesByPublication(rows).map(row=>row.id)).toEqual(['new','old','unknown-a','unknown-b']);
  });
  it('never relabels a fresh option watch or armed setup as an entry trigger',()=>{
    for (const status of ['WATCH_ONLY','WATCHLIST','WATCH_CE','WATCH_PE','WATCHING','ARMED','SETUP_FORMING','WAIT']) {
      const result=researchTiming({status,entry_at:'2026-10-02T05:59:00Z',segment:'FNO'},null,now);
      expect(result.label).toBe('WATCH · time unavailable · NOT ENTERED');
      expect(result.note).toContain('risk approval');
    }
  });
  it('keeps stocks and F&O in separate lists',()=>{
    const segmented={stocks:{buy:[{symbol:'EQ'}],sell:[]},fno:{calls:[{symbol:'CE',segment:'FNO'}],puts:[]}};
    expect(researchRows(segmented,'buy','stocks').map(r=>r.symbol)).toEqual(['EQ']);
    expect(researchRows(segmented,'buy','fno').map(r=>r.symbol)).toEqual(['CE']);
    const merged={sell:[{symbol:'SE',status:'APPROACHING'},{symbol:'PE',family:'STAGED_BREAKDOWN'},{symbol:'IX',horizon:'OPTION'}]};
    expect(researchRows(merged,'sell','stocks').map(r=>r.symbol)).toEqual(['SE']);
    expect(researchRows(merged,'sell','fno').map(r=>r.symbol)).toEqual(['PE','IX']);
  });
});
it('deduplicates pinned/feed stories by source URL and retains later pages',()=>{
  const old=[{id:'one',url:'https://publisher.test/a',title:'old'},{id:'two',url:'https://publisher.test/b'}];
  const result=mergeStories(old,[{id:'new-one',url:'https://publisher.test/a#fragment',title:'updated'}]);
  expect(result).toHaveLength(2);expect(result[0].title).toBe('updated');expect(result[1].id).toBe('two');
});
