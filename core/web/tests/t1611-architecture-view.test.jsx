// T-1611 (owner, 24 Oct 2026): the current-architecture view shows the generated drawings with their plain-words notes,
// the safety boundary first, every service's role, in vertical columns. Fixture data; the committed architecture.json
// is checked too (it must render and name files that exist). Staleness of that file: tests/ops/test_t1611_architecture_diagrams.py.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import ArchitectureView, { COLUMNS, SCHEMA, shortPath } from '../components/development/architecture/ArchitectureView.jsx';

const CURRENT = path.join(__dirname, '..', 'public', 'architecture', 'current');
const svg = (label) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 100" role="img" aria-label="${label}"><text class="mm-t">${label}</text></svg>`;
const diagram = (id, title) => ({ id, title, claim: `${title} claim`, file: `${id}.svg`, svg: svg(`${title} drawing`),
  legend: [`${title} note one`, `${title} note two`] });

const fixture = () => ({
  schema: SCHEMA,
  sources: ['deploy/docker/compose.yaml', 'core/config/batches.yaml'],
  safety: ['MarketMind never places, modifies or cancels a broker order.', 'AI never approves a trade.'],
  parts: [
    { name: 'web', port: 3000, does: 'every page you open', on_demand: false, capture: false, restart: 'pages pause' },
    { name: 'jobs', port: null, does: 'night batches', on_demand: false, capture: true, restart: 'a job waits' },
    { name: 'ai', port: 8766, does: 'local AI', on_demand: true, capture: false, restart: 'AI pauses' },
  ],
  diagrams: [
    diagram('1-containers', 'Containers and ports'), diagram('2-market-data-flow', 'Market-data flow'),
    diagram('3-stores', 'Stores and retention'), diagram('4-batches', 'Batches'), diagram('5-environments', 'Environments'),
  ],
});

const order = (html, ids) => ids.map((id) => html.indexOf(`data-testid="arch-${id}"`));

describe('T-1611 architecture view', () => {
  it('T-2589: "Drawn from N files" lists each file as a short path in plain text, the full path as its title', () => {
    const html = renderToStaticMarkup(<ArchitectureView summary={fixture()} />);
    expect(html).toContain('Drawn from 2 files');
    expect(html).toContain('<li data-source="deploy/docker/compose.yaml" title="deploy/docker/compose.yaml">docker/compose.yaml</li>');
    expect(html).toContain('<li data-source="core/config/batches.yaml" title="core/config/batches.yaml">config/batches.yaml</li>');
    expect(shortPath('core/web/lib/desk-logic/desk-poll.js')).toBe('desk-logic/desk-poll.js');
    expect(shortPath('')).toBe('unnamed file');
  });
  it('shows every drawing inline with its claim, its notes and a link to the file', () => {
    const html = renderToStaticMarkup(<ArchitectureView summary={fixture()} />);
    for (const d of fixture().diagrams) {
      expect(html).toContain(`data-testid="arch-${d.id}"`);
      expect(html).toContain(`aria-label="${d.title} drawing"`);   // the SVG itself, not an <img>
      expect(html).toContain(`${d.title} claim`);
      for (const note of d.legend) expect(html).toContain(note);
      expect(html).toContain(`href="/architecture/current/${d.file}"`);
    }
  });

  it('puts the no-order safety boundary first and lists what each part does, with port and role tags', () => {
    const html = renderToStaticMarkup(<ArchitectureView summary={fixture()} />);
    const first = html.indexOf('data-testid="arch-safety"');
    expect(first).toBeGreaterThan(-1);
    expect(Math.min(...order(html, ['parts', '1-containers', '3-stores']))).toBeGreaterThan(first);
    expect(html).toContain('MarketMind never places, modifies or cancels a broker order.');
    expect(html).toContain('data-testid="arch-part-web"');
    expect(html).toMatch(/arch-part-jobs[\s\S]*no port[\s\S]*records market data/);
    expect(html).toMatch(/arch-part-ai[\s\S]*:8766[\s\S]*on demand/);
    expect(html).toContain('If it restarts: a job waits');
  });

  it('lays the cards out in vertical columns in the configured order, never dropping a new drawing', () => {
    const summary = fixture();
    summary.diagrams.push(diagram('6-new', 'A new drawing'));
    const html = renderToStaticMarkup(<ArchitectureView summary={summary} />);
    for (const ids of COLUMNS) {
      const at = order(html, ids);
      expect(at.every((x) => x > -1)).toBe(true);
      expect([...at].sort((a, b) => a - b)).toEqual(at);
    }
    expect(html).toContain('data-testid="arch-6-new"');
  });

  it('says so instead of drawing when the file has another format, and shows loading before the read', () => {
    const wrong = renderToStaticMarkup(<ArchitectureView summary={{ ...fixture(), schema: 'mm.other.v9' }} />);
    expect(wrong).toContain('role="alert"');
    expect(wrong).toContain('unknown format (mm.other.v9)');
    expect(wrong).not.toContain('data-testid="arch-1-containers"');
    const loading = renderToStaticMarkup(<ArchitectureView />);
    expect(loading).toContain('Loading the architecture drawings');
  });

  it('renders the committed architecture.json, and every drawing it names is served beside it', () => {
    const summary = JSON.parse(fs.readFileSync(path.join(CURRENT, 'architecture.json'), 'utf8'));
    const html = renderToStaticMarkup(<ArchitectureView summary={summary} />);
    expect(summary.schema).toBe(SCHEMA);
    for (const d of summary.diagrams) {
      expect(fs.existsSync(path.join(CURRENT, d.file)), d.file).toBe(true);
      expect(html).toContain(`data-testid="arch-${d.id}"`);
    }
    for (const part of summary.parts) expect(html).toContain(`data-testid="arch-part-${part.name}"`);
    expect(html).toContain('never places, modifies or cancels a broker order');
  });
});
