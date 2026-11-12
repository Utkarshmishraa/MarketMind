// T-3086 (6 Nov: Docker's disk file 107.5 GB for about 54 GB of data, while System › Storage showed only the VM's ~1 TB
// view): the Backups and disks card shows Docker's disk file against the data it holds and the weekly compact that gives
// the gap back (the service's disk_files rows). Fails on the old code: storage-model had no diskFileRows and the
// Backups and disks card carried no disk files.
import {describe, expect, it} from 'vitest';
import {actNowItems, diskFileRows, storeGroups} from '../components/system/storage-model';
import STORAGE from './fixtures/t1516-storage-view.json';

const NOW = Date.parse('2026-11-08T10:00:00+05:30');

describe('T-3086 disk file against its data', () => {
  it('shows the file size, the data and what a compact gives back, then the compact', () => {
    const [file, compact] = diskFileRows(STORAGE);
    expect(file).toMatchObject({id: 'docker_file', name: 'Docker disk file', value: '74.2 GB', tone: 'ok',
      facts: ['57.0 GB data', '17.2 GB to give back']});
    expect(file.why).toMatch(/74\.2 GB on the drive for 57\.0 GB of data/);
    expect(compact).toMatchObject({id: 'compact', value: 'Never', level: 'check', tone: 'act',
      facts: ['every 7 days']});
    expect(compact.why).toMatch(/Refused: 8 container\(s\) still run/);
  });

  it('a compact that succeeded shows its IST time; unmeasured sizes are a dash, never 0', () => {
    const view = {disk_files: [
      {id: 'docker_file', name: 'Docker disk file', level: 'check', file_gb: null, data_gb: null, slack_gb: null, why: 'not measured yet'},
      {id: 'compact', name: 'Disk file compact', level: 'ok', last_ok_at: '2026-11-07T05:12:00+00:00', schedule: null, why: 'ok'}]};
    const [file, compact] = diskFileRows(view);
    expect(file.value).toBe('—');
    expect(file.facts).toEqual(['— data', '— to give back']);
    expect(compact.value).toMatch(/^07 Nov 10:42$|^7 Nov 10:42$/);
    expect(compact.facts).toEqual(['no schedule recorded']);
    expect(diskFileRows({})).toEqual([]);
  });

  it('a compact never done is in Act now and the Backups and disks card carries the disk files', () => {
    expect(actNowItems(STORAGE, NOW).some(i => i.kind === 'diskfile' && i.id === 'compact' && i.level === 'check')).toBe(true);
    const copies = storeGroups(STORAGE, NOW).find(g => g.id === 'copies');
    expect(copies.diskFiles.map(f => f.id)).toEqual(['docker_file', 'compact']);
  });
});
