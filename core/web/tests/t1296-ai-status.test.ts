import {describe, expect, it} from 'vitest';
import {AI_OFF_TEXT, aiStatus} from '../components/ai/model';
import {newsKpis} from '../components/ai/news/news-screens';

// T-1296: a slow AI status read is 'AI busy' with the age of the last good read, never 'AI is off'. SIMULATED inputs.
const NOW = Date.parse('2026-10-22T05:30:40Z');
const SLOW = 'AI is running but its status read was too slow (trading never waits on it)';

describe('aiStatus', () => {
  it('reads OK as on, the slow message as busy with an age, everything else as off', () => {
    expect(aiStatus({state: 'OK'})).toEqual({kind: 'on', text: 'AI on'});
    expect(aiStatus({state: 'UNAVAILABLE', message: SLOW}, '2026-10-22T05:30:00Z', NOW)).toEqual({kind: 'busy', text: 'AI busy · status 40 s old'});
    expect(aiStatus({state: 'UNAVAILABLE', message: SLOW}, null, NOW).text).toBe('AI busy · status not read yet');
    expect(aiStatus({state: 'UNAVAILABLE', message: AI_OFF_TEXT})).toEqual({kind: 'off', text: AI_OFF_TEXT});
    expect(aiStatus({state: 'UNAVAILABLE'}).kind).toBe('off');
    expect(aiStatus(undefined).kind).toBe('unknown');
  });

  it('T-3953: the model\'s own check decides when the activity report is not OK (the AI page\'s source), never "AI is off" while it is loaded', () => {
    const off = {state: 'UNAVAILABLE', message: AI_OFF_TEXT};
    expect(aiStatus(off, null, NOW, {state: 'loaded'})).toEqual({kind: 'on', text: 'AI on'});
    expect(aiStatus(off, null, NOW, {state: 'idle'}).kind).toBe('on');
    expect(aiStatus(off, null, NOW, {state: 'loading'}).kind).toBe('busy');
    expect(aiStatus(undefined, null, NOW, {state: 'loaded'}).kind).toBe('on');
    expect(aiStatus(off, null, NOW, {state: 'unavailable'})).toEqual({kind: 'off', text: AI_OFF_TEXT});
    expect(aiStatus(off, null, NOW, null).kind).toBe('off');
  });

  it('the News Feed KPI says AI busy at the info level, not Stored / AI is off', () => {
    const page = {items: [], total: 0, fetchedAt: '2026-10-22T05:30:00Z', ingestion: {sourceCount: 3, errors: []}} as never;
    const feed = newsKpis([page], {stories: [], view: {mine: [], watch: [], other: [], market: []}, aiBusy: 'AI busy · status 40 s old', now: NOW}).find((k) => k.id === 'feed')!;
    expect(feed).toMatchObject({value: 'OK', change: 'AI busy · status 40 s old', state: 'info'});
  });
});
