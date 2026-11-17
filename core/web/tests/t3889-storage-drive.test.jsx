// T-3889 (17 Nov 2026: System showed "Docker data disk 951.7 GB free, about 568 days" while D: had 109 GB, because the
// row read the virtual disk inside Docker): the disks row is the data drive's own free space, names what fills it
// (the Docker and WSL disk files, the data folders), its days left and what the compaction can give back. Fails on the
// old code: the row was "docker" with no consumers, no days left and no give-back fact.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {viewOf} from './support/system-view';
import {diskRows, storageKpis} from '../components/system/storage-model';

const F = vi.hoisted(() => ({}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], kpis = []}) => <div>{kpis.map(k => <i key={k.id} data-kpi={k.id}>{k.label}</i>)}
    {cards.map(c => <section key={c.id} data-card={c.id}>{c.body}</section>)}</div>}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));

const GIB = 2 ** 30;
const DRIVE = {id: 'drive', name: 'Data drive D:', level: 'ok', free_bytes: 109 * GIB, total_bytes: 476 * GIB,
  growth_bytes_per_day: 1.68 * GIB, headroom_days: 64.9, measured_at: '2026-11-17T05:44:00+00:00', slack_gb: 79.4,
  basis: "local-data's folders over the last 7 days, plus the stores inside Docker's disk file",
  why: '109.0 GB free, about 65 days at the current growth; 79 GB can be given back by the compaction: it needs the stack at rest',
  consumers: [{name: 'Docker disk file', gb: 106.8}, {name: 'WSL Ubuntu disk file', gb: 56.2}, {name: 'server-state folder', gb: 9}]};
const VIEW = {level: 'ok', headline: 'ok', backups: [], stores: [], disk_files: [], problems: [], total_bytes: null,
  disks: [DRIVE, {id: 'backup', name: 'Backup drive', level: 'ok', free_bytes: 109 * GIB, total_bytes: 476 * GIB}]};

describe('T-3889 the data drive row', () => {
  it('reads the drive, its consumers, days left and the give-back in words', () => {
    const [drive, backup] = diskRows(VIEW);
    expect(drive).toMatchObject({id: 'drive', name: 'Data drive D:', free: '109 GB', left: 'about 65 days left',
      giveBack: '79 GB the compaction can give back'});
    expect(drive.consumers).toEqual([{name: 'Docker disk file', size: '106.8 GB'}, {name: 'WSL Ubuntu disk file', size: '56.2 GB'},
      {name: 'server-state folder', size: '9.0 GB'}]);
    expect(backup).toMatchObject({consumers: [], giveBack: '', left: ''});
    const kpi = storageKpis(VIEW).find(k => k.id === 'drive');
    expect(kpi).toMatchObject({label: 'Data drive D:', value: '109 GB', change: '~65 days left', asOf: DRIVE.measured_at});
  });

  it('the card shows the drive, never the virtual disk', async () => {
    F.view = viewOf({storage: VIEW});
    const {useStorageCards} = await import('../components/system/StorageCards.jsx');
    const {PageLayout} = await import('@/components/ui');
    const Storage = () => { const {kpis, cards} = useStorageCards(); return <PageLayout label="System" kpis={kpis} cards={cards} />; };
    const html = await renderWithQuery(<Storage />);
    expect(html).toContain('data-disk="drive"');
    expect(html).toContain('Data drive D:');
    expect(html).toMatch(/109 GB(<!-- -->)? free/);
    expect(html).toContain('about 65 days left');
    expect(html).toContain('79 GB the compaction can give back');
    expect(html).toMatch(/data-testid="storage-drive-consumers"[^]*Docker disk file[^]*106\.8 GB[^]*WSL Ubuntu disk file/);
    expect(html).not.toContain('Docker data disk');
  });
});
