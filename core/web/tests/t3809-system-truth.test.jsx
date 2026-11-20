// @vitest-environment node
// T-3809 (owner 17 Nov 2026, System page): cut-off texts ("1 job(s) failed (mood history); 60…", "slow: p95 0.20 s vs
// usual…"), "Since: Not known" for Jobs and Collector, and jobs memory "5 GB / 12 GB" (the previous evening's sample under
// the night limit, read as now). Fails on the old code: six words and an ellipsis, "Not known", no sample time.
import {describe, expect, it} from 'vitest';
import {glanceWords, serviceRow} from '../components/system/ServiceCards';
import {memoryLines} from '../components/system/reliability-model';

const svc = (id, stats = []) => ({id: `svc-${id}`, title: id, health: 'OK', degrading: false, reasons: [], stats});

describe('T-3809 System page truth', () => {
  it('a glance is the first clause, never a sentence cut mid-way', () => {
    // the face holds at most six words (layout glanceWords); the whole sentence is the tooltip and the drawer
    expect(glanceWords('1 job(s) failed (mood_history), runs again 16:00 IST; 60 of 61 jobs done (latest run of each)'))
      .toBe('1 job(s) failed');
    expect(glanceWords('slow: 0.20 s (p95; usually 0.05 s, over 3x the 7-day same-hour baseline)')).toBe('slow: 0.20 s');
    expect(glanceWords('p95 4552.52 ms is over 1.5x the 7-day same-hour baseline')).toBe('p95 4552.52 ms is over 1.5x…');
    expect(glanceWords('None')).toBe('None');
  });

  it('a service the board does not probe says when its container started, else "Not tracked"', () => {
    expect(serviceRow(svc('jobs'), {memory: {value: '4.2 GB / 4.5 GB', started: '2026-11-17T01:22:30Z'}}).since)
      .toMatch(/^Up since (Tue 17 Nov )?06:52$/);
    expect(serviceRow(svc('collector')).since).toBe('Not tracked');
  });

  it('an old memory sample says its time and gives no start time', () => {
    const body = {day: '2026-11-16', computed_at: '2026-11-17T03:15:00Z', measures: [{id: 'memory', status: 'measured', limits: {warn_pct: 75},
      services: [{service: 'jobs', now_mb: 5126, limit_mb: 12288, at: '2026-11-16T18:21:43Z', high_mb: 10217, day_start_mb: 1676,
        day_start_at: '2026-11-15T19:41:43Z', since_start_mb: 10, since_at: '2026-11-16T17:20:43Z', started_at: '2026-11-16T16:00:00Z', level: 'info', why: []},
      {service: 'ideas', now_mb: 300, limit_mb: 4096, at: '2026-11-17T03:10:00Z', day_start_mb: 300, day_start_at: '2026-11-17T03:10:00Z',
        since_start_mb: 0, since_at: '2026-11-17T03:10:00Z', started_at: '2026-11-17T03:09:00Z', level: 'info', why: []}]}]};
    const lines = memoryLines(body);
    expect(lines.jobs.value).toMatch(/\(not sampled since Mon 16 Nov 23:51\)$/);
    expect(lines.jobs.started).toBeNull();
    expect(lines.ideas.value).not.toMatch(/sampled/);
    expect(lines.ideas.started).toBe('2026-11-17T03:09:00Z');
  });
});
