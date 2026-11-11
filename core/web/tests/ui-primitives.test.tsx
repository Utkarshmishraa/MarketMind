import {describe, expect, it} from 'vitest';
import {readFileSync, readdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {renderToStaticMarkup} from 'react-dom/server';
import {
  Card, CHIP_STATES, DataTable, EmptyState, ErrorState, Loading, PageGrid, Section, Sparkline, StatTile, StatusChip,
  KeyValueRows, KpiStrip, DrawerProvider,
} from '../components/ui';
import {KPI_OPENS} from '../components/ui/KpiStrip';
import type {ChipState, Column} from '../components/ui';
import {sortRows, visibleWindow} from '../components/ui/DataTable';

// T-1212 (owner 22 Oct): the shared dumb primitives. Fixture data only.
const html = (node: Parameters<typeof renderToStaticMarkup>[0]) => renderToStaticMarkup(node);
const ALL: ChipState[] = ['LIVE', 'STALE', 'DELAYED', 'REPLAY', 'SHADOW', 'RESEARCH', 'APPROVED', 'ACTIVE', 'UNAVAILABLE', 'OFF', 'INSUFFICIENT', 'UNCALIBRATED',
  'OK', 'WARN', 'FAULT', 'DEGRADING'];

describe('StatusChip', () => {
  it('every state shows its word and a shape, never colour alone', () => {
    expect(Object.keys(CHIP_STATES).sort()).toEqual([...ALL].sort());
    for (const state of ALL) {
      const out = html(<StatusChip state={state} />);
      expect(out).toContain(`data-state="${state}"`);
      expect(out).toContain(`>${CHIP_STATES[state].word}</span>`);   // T-1473: UNCALIBRATED reads NOT YET TESTED
      expect(out).toMatch(/<svg[^>]*data-shape="\w+"/);
      expect(out).toContain('aria-hidden="true"');
    }
  });
  it('a custom label keeps the state word in the accessible name, with the age', () => {
    const out = html(<StatusChip state="LIVE" label="Kite connected" detail="checked 40 s ago" />);
    expect(out).toContain('aria-label="LIVE: Kite connected, checked 40 s ago"');
    expect(out).toContain('>Kite connected</span>');
    expect(out).toContain('checked 40 s ago');
  });
  it('an unknown state reads UNAVAILABLE, never green', () => {
    const out = html(<StatusChip state={'BOGUS' as ChipState} />);
    expect(out).toContain('data-state="UNAVAILABLE"');
    expect(out).toContain('data-tone="muted"');
  });
});

describe('Card, Section, PageGrid', () => {
  it('Card renders title, state, meta, actions, body and footer slots', () => {
    const out = html(<Card id="c1" title="Server" state={<StatusChip state="LIVE" />} meta="API on :8000"
      actions={<button type="button">Open</button>} footer="as of 10:42 IST">body text</Card>);
    for (const part of ['id="c1"', '<h3', '>Server</h3>', 'data-state="LIVE"', 'API on :8000', '>Open</button>', 'body text', '<footer', 'as of 10:42 IST']) expect(out).toContain(part);
  });
  it('Card leaves out empty slots', () => {
    const out = html(<Card title="Bare">x</Card>);
    expect(out).not.toContain('<footer');
    expect(out).not.toContain('<p');
  });
  it('Section labels its region by its heading', () => {
    const out = html(<Section title="Systems" meta="7 services">kids</Section>);
    const id = /<h2 id="([^"]+)"/.exec(out)?.[1];
    expect(id).toBeTruthy();
    expect(out).toContain(`aria-labelledby="${id}"`);
    expect(out).toContain('7 services');
  });
  it('PageGrid puts cards in columns and only the strip spans the width', () => {
    const out = html(<PageGrid strip={<span>summary</span>} column="lg" label="Board"><Card title="A" /><Card title="B" /></PageGrid>);
    expect(out).toContain('data-column="lg"');
    expect(out).toContain('summary');
    expect(out.match(/data-ui="card"/g)).toHaveLength(2);
    expect(html(<PageGrid><Card title="A" /></PageGrid>)).toContain('data-column="md"');
  });
  it('a labelled PageGrid is a named group (aria-label on a role-less div is prohibited ARIA)', () => {
    expect(html(<PageGrid label="Stories" />)).toContain('role="group" aria-label="Stories"');
    expect(html(<PageGrid />)).not.toContain('role=');
  });
});

describe('StatTile and Sparkline', () => {
  it('shows value, unit, delta with an arrow, sparkline slot and footnote', () => {
    const out = html(<StatTile label="p95" value="182" unit="ms" delta={{text: '+12 ms', direction: 'up'}}
      sparkline={<Sparkline points={[1, 2, 3]} label="p95, 24 h" />} footnote="as of 10:42" state={<StatusChip state="STALE" />} />);
    for (const part of ['>182</span>', '>ms</span>', 'data-direction="up"', '▲', '+12 ms', 'p95, 24 h', 'as of 10:42', 'data-state="STALE"']) expect(out).toContain(part);
    expect(html(<StatTile label="x" value="1" delta={{text: '-3', direction: 'down'}} />)).toContain('▼');
  });
  it('a missing value is an em dash read as unavailable, with no unit', () => {
    for (const value of [null, undefined, '']) {
      const out = html(<StatTile label="RSS" value={value} unit="MB" />);
      expect(out).toContain('aria-label="unavailable"');
      expect(out).toContain('—');
      expect(out).not.toContain('>MB<');
    }
  });
  it('Sparkline draws a path, breaks at null gaps and labels no-data honestly', () => {
    const out = html(<Sparkline points={[1, 3, null, 2, 4]} label="trend" />);
    expect(out).toContain('aria-label="trend"');
    const d = /<path d="([^"]+)"/.exec(out)?.[1] || '';
    expect(d.match(/M/g)).toHaveLength(2);
    for (const points of [[], [5], [null, null]]) {
      const empty = html(<Sparkline points={points} label="trend" />);
      expect(empty).toContain('aria-label="trend: no trend data"');
      expect(empty).toContain('data-empty="true"');
    }
  });
});

describe('Empty, error and loading states', () => {
  it('EmptyState takes an action (its three states: tests/t1098-empty-state.test.jsx)', () => {
    const out = html(<EmptyState title="No strategies saved yet" action={<a href="/x">Open</a>}>Build one above</EmptyState>);
    for (const part of ['class="empty-state"', 'data-state="none"', 'role="status"', 'No strategies saved yet', 'Build one above', 'href="/x"']) expect(out).toContain(part);
  });
  it('ErrorState is an alert with a message and retry slot', () => {
    const out = html(<ErrorState message="Orchestrator answered HTTP 503" action={<button type="button">Retry</button>} />);
    for (const part of ['role="alert"', 'Could not load', 'HTTP 503', '>Retry</button>']) expect(out).toContain(part);
  });
  it('Loading is a labelled busy status with skeleton lines', () => {
    const out = html(<Loading label="Loading system status" lines={4} />);
    expect(out).toContain('aria-busy="true"');
    expect(out).toContain('Loading system status');
    expect(out.match(/aria-hidden="true"/g)).toHaveLength(4);
  });
});

type Row = {id: string; name: string; p95: number | null};
const columns: Column<Row>[] = [
  {key: 'name', header: 'Service', sortValue: (r) => r.name},
  {key: 'p95', header: 'p95', align: 'end', sortValue: (r) => r.p95, render: (r) => (r.p95 === null ? '—' : `${r.p95} ms`)},
  {key: 'note', header: 'Note', render: () => 'n'},
];
const rows: Row[] = [{id: 'a', name: 'Server', p95: 120}, {id: 'b', name: 'Tracker', p95: null}, {id: 'c', name: 'Orchestrator', p95: 80}];

describe('DataTable', () => {
  it('renders every row and marks sortable headers; unsortable columns have no button', () => {
    const out = html(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} label="Services" />);
    expect(out).toContain('aria-label="Services"');
    expect(out.match(/<tbody>.*<\/tbody>/s)?.[0].match(/<tr /g)).toHaveLength(3);
    expect(out.match(/aria-sort="none"/g)).toHaveLength(2);
    expect(out.match(/<button/g)).toHaveLength(2);
  });
  it('initialSort orders rows and sets aria-sort; missing values sort last both ways', () => {
    const out = html(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} label="S" initialSort={{key: 'p95', dir: 'desc'}} />);
    expect(out).toContain('aria-sort="descending"');
    expect(out.indexOf('120 ms')).toBeLessThan(out.indexOf('80 ms'));
    expect(sortRows(rows, columns[1], 'asc').map((r) => r.id)).toEqual(['c', 'a', 'b']);
    expect(sortRows(rows, columns[1], 'desc').map((r) => r.id)).toEqual(['a', 'c', 'b']);
    expect(sortRows(rows, columns[2], 'asc').map((r) => r.id)).toEqual(['a', 'b', 'c']);
  });
  it('no rows shows the empty slot instead of a table', () => {
    const out = html(<DataTable columns={columns} rows={[]} rowKey={(r) => r.id} label="S" empty={<EmptyState title="No services" />} />);
    expect(out).not.toContain('<table');
    expect(out).toContain('No services');
  });
  it('virtualises above the threshold: only the visible window plus spacers is rendered', () => {
    const many: Row[] = Array.from({length: 500}, (_, i) => ({id: `r${i}`, name: `svc ${i}`, p95: i}));
    const out = html(<DataTable columns={columns} rows={many} rowKey={(r) => r.id} label="Many" height={320} />);
    expect(out).toContain('data-virtual="true"');
    expect(out).toContain('aria-rowcount="501"');
    const bodyRows = out.match(/<tr aria-rowindex/g) || [];
    expect(bodyRows.length).toBeGreaterThan(0);
    expect(bodyRows.length).toBeLessThan(40);
    expect(out).toContain('data-spacer="bottom"');
    expect(visibleWindow(500, 3200, 320)).toEqual({start: 92, end: 118});
    const few = html(<DataTable columns={columns} rows={many.slice(0, 200)} rowKey={(r) => r.id} label="Few" />);
    expect(few).not.toContain('data-virtual');
    expect(few.match(/<tr aria-rowindex/g)).toHaveLength(200);
  });
});

describe('KPI tile (owner 10 Nov 2026: too many "?")', () => {
  it('draws no "?" mark; its accessible label says the tile opens its source and rule, and names the source', () => {
    const out = html(<DrawerProvider><KpiStrip kpis={[{id: 'gap', label: 'Opening gap', value: '+42', help: 'Open vs yesterday’s close.', source: 'exchange'}]} /></DrawerProvider>);
    expect(out).not.toMatch(/>\?</);
    expect(out).not.toContain('class="ui-q"');
    expect(out).toMatch(new RegExp(`data-kpi="gap"[^>]*aria-label="[^"]*source: exchange · ${KPI_OPENS}"`));
  });
});

describe('primitive rules', () => {
  // T-1398: the one-layout components (KpiStrip, CardGrid, ...) stand on the shared pure core lib/ui-core and the
  // generated layout numbers lib/ui-layout.js (no DOM, no fetch, no domain rule: T-1394 section 5); nothing else from lib/.
  it('primitives import no lib/ or domain code and never fetch', () => {
    const dir = fileURLToPath(new URL('../components/ui/', import.meta.url));
    for (const file of readdirSync(dir).filter((f) => f.endsWith('.tsx'))) {
      const src = readFileSync(dir + file, 'utf8');
      expect(src, file).not.toMatch(/from ['"](@\/lib\/(?!ui-core\/|ui-layout\.js['"])|\.\.\/|@\/components\/(?!ui))/);
      expect(src, file).not.toMatch(/\bfetch\(|useQuery|backendFetch/);
    }
  });
  it('existing primitives still work through the index', () => {
    expect(html(<KeyValueRows rows={[{label: 'Mode', value: 'SHADOW'}]} />)).toContain('SHADOW');
  });
});
