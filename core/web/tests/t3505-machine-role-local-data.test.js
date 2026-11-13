// T-3505 (owner 13 Nov 2026: the repository is public): the live machines list is kept on the PC in the gitignored
// local-data folder, never in deploy/. The web server reads it from there; without it the role stays not set.
import {beforeEach, describe, expect, it, vi} from 'vitest';
import os from 'node:os';
import path from 'node:path';

const files = new Map();
vi.mock('node:fs/promises', () => ({
  readFile: async file => {
    if (files.has(file)) return files.get(file);
    throw Object.assign(new Error(`ENOENT ${file}`), {code: 'ENOENT'});
  },
}));

const {loadMachine} = await import('@/components/system/server-config');

describe('T-3505 machine role reads local-data/live-machines.txt', () => {
  const root = path.resolve('/repo');
  beforeEach(() => { files.clear(); vi.stubEnv('MARKETMIND_ROLE', ''); });

  it('a host listed in local-data/live-machines.txt is live', async () => {
    files.set(path.join(root, 'local-data', 'live-machines.txt'), `# c\n${os.hostname()}\n`);
    expect(await loadMachine(root)).toEqual({role: 'live', source: 'hostname in local-data/live-machines.txt'});
  });

  it('the old deploy/live-machines.txt is not read, and no list leaves the role not set', async () => {
    files.set(path.join(root, 'deploy', 'live-machines.txt'), `${os.hostname()}\n`);
    const machine = await loadMachine(root);
    expect(machine.role).toBe(null);
    expect(machine.source).toMatch(/^not set/);
  });
});
