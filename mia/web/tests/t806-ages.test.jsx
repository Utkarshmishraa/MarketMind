import {describe, expect, it} from 'vitest';
import {ageSeconds, ageText as dashboardAge, clampAge, timestampAge, sourceClockSkewTitle, refreshedAgo} from '../lib/ist-format';
import {freshness} from '../components/dashboard/model';
import {ageText as personalAge, stripFigures, underlyingLine} from '../components/personal/model';
import {positionPriceStatus, livePriceLine} from '../components/personal/live-prices';
import {ageState} from '../components/chart/model';
import {dataState} from '../components/market-insight/lib/labels';
import {ageText as insightAge} from '../components/market-insight/model';
import {kiteChip} from '../components/shell/market-panel';
import {dataFreshness} from '../lib/data-freshness';
import {dataCheck, routineAt} from '../lib/readiness';
import {configContext} from './support/config-context.js';
import {ageLabel, bannerItems} from '../components/alerts-global/model';
import {computeIndicatorTally} from '../lib/indicator-tally';
import {formatPublishedAt} from '../components/ai/news/model';

const NOW = Date.parse('2026-10-15T07:00:00Z'), FUTURE = '2026-10-15T07:00:06Z';
const TITLE = 'source clock ahead of this PC by 6 s';
const config = configContext();   // the Orchestrator's config/context answer (T-1208)

describe('T-806 one age clamp, signed skew metadata', () => {
  it('preserves unknown and positive ages and clamps negative ages once', () => {
    expect(clampAge(-6)).toBe(0); expect(clampAge(1.5)).toBe(1.5);
    for (const v of [null, undefined, NaN, Infinity]) expect(clampAge(v)).toBeNull();
    expect(timestampAge(FUTURE,NOW)).toEqual({seconds:0,title:TITLE});
    expect(timestampAge(null,NOW)).toEqual({seconds:null});
    expect(sourceClockSkewTitle(-6)).toBe(TITLE);
    expect(refreshedAgo(NOW+6000,NOW)).toBe('refreshed 0 s ago');
    expect(refreshedAgo(NOW-15000,NOW)).toBe('refreshed 15 s ago');
  });
  for (const [name, fn] of [['dashboard',dashboardAge],['personal',personalAge],['insight',s=>insightAge({age:s})],['alerts',ageLabel]]) {
    it(`${name} numeric formatter never renders a signed age`, () => {expect(fn(-6)).toBe('0 s'); expect(fn(6)).toBe('6 s');});
  }
  it('dashboard stamps retain the skew alongside freshness', () => {
    expect(ageSeconds(FUTURE,NOW)).toBe(0);
    expect(freshness(FUTURE,NOW,120,{id:'ACTIVE'})).toMatchObject({age:0,title:TITLE});
  });
  it('Insight data state retains the skew through its age formatter', () => {
    const st=dataState({data:{timestamp:FUTURE},session:{is_market_open:true},now:NOW});
    expect(st).toMatchObject({age:0,title:TITLE}); expect(insightAge(st)).toBe('0 s');
  });
  it('chart age state retains skew in live, frozen and closed states', () => {
    for(const phase of [{},{closed:true},{frozen:true}]) {
      const st=ageState((NOW+6000)/1000,NOW/1000,120,phase);
      expect(st).toMatchObject({secs:0,title:TITLE}); expect(st.text).toContain('0 s');
    }
  });
  it('header Data chip retains the quote source skew; the Kite chip carries no quote age', () => {
    const d=dataFreshness({status:{stamps:[FUTURE],at:NOW},now:NOW,staleSeconds:120});
    expect(d.text).toMatch(/^Prices 0 s · /); expect(d.title).toContain(TITLE);
    const k=kiteChip({kite:{connected:true},machine:{role:'live'}},NOW,{id:'ACTIVE'});
    expect(k.text).not.toMatch(/\d+ s\b/); expect(k.full).not.toContain(TITLE);
  });
  it('Session data health explains the future quote and chain stamps', () => {
    const c=dataCheck({config,routine:routineAt(config,NOW),now:NOW,
      indices:{indices:[{timestamp:FUTURE}]},chainSnapshots:{date:'2026-10-15',symbols:{NIFTY:{last:FUTURE}}}});
    expect(c.skewTitle).toBe(TITLE); expect(c.lines.join(' ')).toContain('0 s');
  });
  it('Personal sync, underlying and stream prices preserve the skew', () => {
    const sync={last_ok_sync_at:FUTURE};
    expect(stripFigures({sync,now:NOW})).toMatchObject({age:0,ageTitle:TITLE});
    expect(underlyingLine({underlying_ltp:23000,underlying_as_of:FUTURE},NOW)).toMatchObject({title:TITLE});
    expect(positionPriceStatus({price_source:'KITE_WS_TICK',price_at:FUTURE},{stream:{connected:true}},NOW)).toMatchObject({title:TITLE});
    expect(livePriceLine({items:[{age_seconds:-6}],receivedAt:NOW},NOW)).toMatchObject({title:TITLE});
  });
  it('signal evidence age in the portfolio uses the same clock-skew presentation', () => {
    const f=computeIndicatorTally({strategies:[{name:'fixture',signals:[{signal:'BUY',date:FUTURE}]}]},null,NOW).factors[0];
    expect(f).toMatchObject({ageTitle:TITLE}); expect(f.note).toContain('last signal 0 s ago');
  });
  it('global alert and news ages retain a future source explanation', () => {
    const effect={id:'e',event:'STOP_HIT',severity:'critical',banner:true};
    const items=bannerItems([effect],{alerts:[{event_id:'e',event_at:FUTURE}]},NOW);
    expect(items[0]).toMatchObject({ageS:0,ageTitle:TITLE});
    expect(formatPublishedAt(FUTURE,NOW)).toMatch(/^0 s ago/);
    expect(formatPublishedAt('2026-10-15T06:00:00Z',NOW)).toBe('15 Oct, 11:30 IST');
  });
});
