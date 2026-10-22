// Owner 21 Oct 2026: the target architecture is the reference for every board and review meeting. The Development page
// links each diagram; every link must point at a file the app serves, and the docs index must name the same files.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import DevelopmentBoard, { ARCHITECTURE, ARCHITECTURE_DETAIL } from '../components/DevelopmentBoard.jsx';

const PUBLIC = path.join(__dirname, '..', 'public', 'architecture');
const DOCS = path.join(__dirname, '..', '..', '..', 'docs', 'architecture', 'target-2026-10');

describe('target architecture reference', () => {
  it('every diagram the Development page links exists in public/architecture, and nothing there is unlinked', () => {
    const linked = [...ARCHITECTURE, ...ARCHITECTURE_DETAIL].map(([, file]) => file);
    for (const file of linked) expect(fs.existsSync(path.join(PUBLIC, file)), file).toBe(true);
    expect(fs.readdirSync(PUBLIC).sort()).toEqual([...linked].sort());
  });
  it('the page renders the links (always visible, above the board)', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><DevelopmentBoard /></QueryClientProvider>);
    expect(html).toContain('data-testid="dev-architecture"');
    for (const [, file] of ARCHITECTURE) expect(html).toContain(`href="/architecture/${file}"`);
  });
  it('the docs index names the same files and the owner specification is saved beside it', () => {
    const readme = fs.readFileSync(path.join(DOCS, 'README.md'), 'utf8');
    for (const [, file] of [...ARCHITECTURE, ...ARCHITECTURE_DETAIL]) expect(readme, file).toContain(`public/architecture/${file}`);
    expect(fs.readFileSync(path.join(DOCS, 'MASTER-SPEC.md'), 'utf8')).toContain('MARKETMIND — FINAL CONSOLIDATED MASTER PROMPT');
  });
});
