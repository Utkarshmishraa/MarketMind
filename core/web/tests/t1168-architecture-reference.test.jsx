// Owner 1 Nov 2026: the hand-drawn target architecture pictures are retired (deleted); the Development page's
// Architecture view keeps only "Architecture as it runs now", the drawings scripts/architecture_diagrams.py generates
// (T-1611), with the files they are drawn from (T-2589: shown as short plain paths, never a blank list; the view's own
// tests are t1611-architecture-view.test.jsx). Old code: a "Target architecture" link row and a "Detail views" menu
// pointing at 12 files that no longer exist.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import ArchitectureView from '../components/development/architecture/ArchitectureView.jsx';
import * as board from '../components/DevelopmentBoard.jsx';

const PUBLIC = path.join(__dirname, '..', 'public', 'architecture');
const CURRENT = JSON.parse(fs.readFileSync(path.join(PUBLIC, 'current', 'architecture.json'), 'utf8'));

describe('the Architecture view: only the generated drawings', () => {
  it('public/architecture holds only the generated current/ folder, and the page exports no target list', () => {
    expect(fs.readdirSync(PUBLIC)).toEqual(['current']);
    expect(board.ARCHITECTURE).toBeUndefined();
    expect(board.ARCHITECTURE_DETAIL).toBeUndefined();
  });
  it('the Development page\'s Architecture view has no target links, only the generated view', () => {
    const html = renderToStaticMarkup(<board.default initialView="architecture" />);
    expect(html).toContain('data-testid="architecture-view"');
    expect(html).not.toContain('Target architecture');
    expect(html).not.toContain('Detail views');
    expect(html).not.toMatch(/href="\/architecture\/(?!current\/)/);
  });
  it('the committed drawings render with every source file named (no blank bullet)', () => {
    const html = renderToStaticMarkup(<ArchitectureView summary={CURRENT} />);
    expect(html).toContain(`Drawn from ${CURRENT.sources.length} files`);
    const items = [...html.matchAll(/<li data-source="([^"]+)" title="[^"]+">([^<]+)<\/li>/g)];
    expect(items.map((m) => m[1])).toEqual(CURRENT.sources);
    for (const [, , shown] of items) expect(shown.trim().length).toBeGreaterThan(0);
  });
});
