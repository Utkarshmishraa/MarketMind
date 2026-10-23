// Owner 21 Oct 2026: the target architecture is the reference for every board and review meeting. The Development page
// links each diagram; every link must point at a file the app serves, and the docs index must name the same files.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import DevelopmentBoard, { ARCHITECTURE, ARCHITECTURE_DETAIL } from '../components/DevelopmentBoard.jsx';

const PUBLIC = path.join(__dirname, '..', 'public', 'architecture');
const DOCS = path.join(__dirname, '..', '..', '..', 'docs', 'architecture', 'target-2026-10');

describe('target architecture reference', () => {
  it('every diagram the Development page links exists in public/architecture, and nothing there is unlinked', () => {
    const linked = [...ARCHITECTURE, ...ARCHITECTURE_DETAIL].map(([, file]) => file);
    for (const file of linked) expect(fs.existsSync(path.join(PUBLIC, file)), file).toBe(true);
    // current/ is the generated CURRENT architecture (T-1611, scripts/architecture_diagrams.py), not a target image
    expect(fs.readdirSync(PUBLIC).filter((f) => f !== 'current').sort()).toEqual([...linked].sort());
  });
  it('the page renders the links in its Architecture view (T-1612: one click away), with the current architecture', () => {
    const html = renderToStaticMarkup(<DevelopmentBoard initialView="architecture" />);
    expect(html).toContain('data-testid="architecture-view"');
    expect(html).toContain('data-testid="dev-architecture"');
    for (const [, file] of ARCHITECTURE) expect(html).toContain(`href="/architecture/${file}"`);
  });
  it('the docs index names the same files and the owner specification is saved beside it', () => {
    const readme = fs.readFileSync(path.join(DOCS, 'README.md'), 'utf8');
    for (const [, file] of [...ARCHITECTURE, ...ARCHITECTURE_DETAIL]) expect(readme, file).toContain(`public/architecture/${file}`);
    expect(fs.readFileSync(path.join(DOCS, 'MASTER-SPEC.md'), 'utf8')).toContain('MARKETMIND — FINAL CONSOLIDATED MASTER PROMPT');
  });
});
