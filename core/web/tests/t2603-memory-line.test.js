import {describe, expect, it} from 'vitest';
import {memoryLines, reliabilityCard} from '../components/system/reliability-model';
import {sizeFromMb} from '../lib/ui-core/size.js';
import {internalTokens} from '../lib/ui-core/plain-words.js';

// T-2603: System › Services shows one memory line per service card from the reliability read's memory measure (the
// host watchdog's hourly docker stats samples). SIMULATED bodies shaped like core/ideas/reliability_day.py memory(),
// Thu 29 Oct 2026. Before T-2603 no card said anything about memory.
const body = () => ({
  day: '2026-10-29',
  measures: [{id: 'memory', status: 'measured', level: 'watch', limits: {warn_pct: 75, growth_mb_per_hour: 50}, limits_status: 'UNCALIBRATED',
    services: [
      {service: 'ideas', now_mb: 580, limit_mb: 4096, high_mb: 610, day_start_mb: 400, day_start_at: '2026-10-29T03:40:00+00:00',
        since_start_mb: 180, since_at: '2026-10-29T03:40:00+00:00', per_hour_mb: 60, level: 'watch', why: ['growing']},
      {service: 'web', now_mb: 463.2, limit_mb: 1024, high_mb: 470, day_start_mb: 440, day_start_at: '2026-10-29T03:00:00+00:00',
        since_start_mb: 31, since_at: '2026-10-27T03:45:00+00:00', per_hour_mb: 0.6, level: 'info', why: []},
    ]}],
});

describe('T-2603 memory line per service', () => {
  it('says now, the limit and the growth since the container started in plain words', () => {
    const lines = memoryLines(body());
    expect(lines.ideas).toMatchObject({text: 'Memory 580 MB of 4 GB, +180 MB since 09:10', value: '580 MB / 4 GB · +180 MB', level: 'watch'});
    expect(lines.ideas.sentence).toBe('Memory 580 MB of 4 GB, +180 MB since 09:10. The day’s high 610 MB, 400 MB at 09:10 (first sample of the day). +60 MB an hour since it warmed up. Watch: growing 60 MB an hour since it warmed up.');
    // a container started on another day names that day
    expect(lines.web).toMatchObject({text: 'Memory 463 MB of 1 GB, +31 MB since 09:15 Tue 27 Oct', value: '463 MB / 1 GB · +31 MB', level: 'info'});
    expect(internalTokens(Object.values(lines).map(l => `${l.text} ${l.sentence}`).join(' '))).toEqual([]);
  });

  it('a share of the limit warns too; sizes read in MB and GB', () => {
    const b = body();
    b.measures[0].services[1] = {...b.measures[0].services[1], level: 'watch', why: ['above_limit_share'], now_mb: 900};
    expect(memoryLines(b).web.sentence).toMatch(/Watch: above 75% of its limit\.$/);
    expect([sizeFromMb(463.2), sizeFromMb(1331.2), sizeFromMb(4096), sizeFromMb(-12), sizeFromMb(31, {sign: true}), sizeFromMb(null)]).toEqual(['463 MB', '1.3 GB', '4 GB', '-12 MB', '+31 MB', '—']);
  });

  it('the daily reliability card carries the memory measure as a line and a tile', () => {
    const card = reliabilityCard(body());
    const line = card.lines.find(l => l.id === 'memory');
    expect(line).toMatchObject({level: 'watch', text: 'Memory to watch: ideas.', title: 'Service memory'});
    expect(line.notes.at(-1)).toBe('Watch above 75% of a service’s limit or growing more than 50 MB an hour (first values, not yet calibrated).');
    expect(card.tiles.find(t => t.id === 'memory')).toMatchObject({value: '1', label: 'services to watch for memory', level: 'watch'});
  });

  it('nothing recorded: no service line, and the card says so', () => {
    const none = {day: '2026-10-29', measures: [{id: 'memory', status: 'not_measured', level: 'info'}]};
    expect(memoryLines(none)).toEqual({});
    expect(memoryLines(undefined)).toEqual({});
    expect(reliabilityCard(none).lines.find(l => l.id === 'memory').text).toMatch(/^Not recorded yet/);
  });
});
