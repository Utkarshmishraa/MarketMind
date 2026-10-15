import {describe, expect, it} from 'vitest';
import path from 'node:path';
import {clampAge, timestampAge, sourceClockSkewTitle, refreshedAgo} from '../lib/ist-format';
import {kiteReadAge} from '../lib/personal-trades';
import {ageSeconds, ageText as dashboardAge, freshness} from '../components/dashboard-v2/model';
import {ageText as personalAge, stripFigures, underlyingLine} from '../components/personal-v2/model';
import {positionPriceStatus, livePriceLine} from '../components/personal-v2/live-prices';
import {ageState} from '../components/chart-v2/model';
import {dataState} from '../components/market-insight/lib/labels';
import {fmtAge, ageText as insightAge} from '../components/market-insight/v2/model';
import {kiteView} from '../components/shell-v2/model';
import {dataCheck, routineAt} from '../components/session-v2/model';
import {loadSessionConfig} from '../components/session-v2/server-config';
import {ageLabel, bannerItems} from '../components/alerts-global/model';
import {computeIndicatorTally} from '../lib/indicator-tally';
import {formatPublishedAt} from '../components/news/NewsPage';
import {formatStoryTime} from '../components/NewsCard';

const NOW = Date.parse('2026-10-15T07:00:00Z'), FUTURE = '2026-10-15T07:00:06Z';
const TITLE = 'source clock ahead of this PC by 6 s';
const config = await loadSessionConfig(path.resolve(__dirname, '../../../../config'));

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
  for (const [name, fn] of [['dashboard',dashboardAge],['personal',personalAge],['insight',fmtAge],['alerts',ageLabel]]) {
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
  it('shared shell Kite view retains the source skew', () => {
    expect(kiteView({kite:{connected:true},machine:'live',phase:{id:'ACTIVE'},stamps:[FUTURE],staleSeconds:120,now:NOW}))
      .toMatchObject({age:0,title:TITLE,short:'Kite · 0 s'});
  });
  it('Session data health explains the future quote and chain stamps', () => {
    const c=dataCheck({config,routine:routineAt(config,NOW),now:NOW,
      indices:{indices:[{timestamp:FUTURE}]},chainSnapshots:{date:'2026-10-15',symbols:{NIFTY:{last:FUTURE}}}});
    expect(c.skewTitle).toBe(TITLE); expect(c.lines.join(' ')).toContain('0 s');
  });
  it('Personal sync, underlying and stream prices preserve the skew', () => {
    const sync={last_ok_sync_at:FUTURE};
    expect(kiteReadAge(sync,NOW)).toMatchObject({seconds:0,title:TITLE});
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
    expect(formatStoryTime(FUTURE,NOW)).toMatch(/^0 s ago/);
    expect(formatPublishedAt(FUTURE,NOW)).toMatch(/^0 s ago/);
    expect(formatPublishedAt('2026-10-15T06:00:00Z',NOW)).toBe('15 Oct, 11:30 IST');
  });
});
