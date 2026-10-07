// T-390: UX design review. Expected values below are written out by hand from the ticket, not derived from the code.
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import {
  effectiveStatus, localWriteRefusal, mergeDesigns, parseRegister, parseReviewLog, validateReview,
} from '../lib/ux-designs.js';
import { loadSpec } from '../lib/ux-designs-store.js';
import SafeMarkdown, { parseBlocks } from '../components/ux/SafeMarkdown.jsx';
import UxDesignReview, { actionsFor } from '../components/ux/UxDesignReview.jsx';

vi.mock('next/navigation', () => ({ usePathname: () => '/ux-designs' }));
vi.mock('next/link', () => ({ default: ({ href, children, ...rest }) => <a href={href} {...rest}>{children}</a> }));

const REPO = fileURLToPath(new URL('../../../../../', import.meta.url));
const LEAD_AT = '2026-10-07T23:59:00+05:30';   // = 2026-10-07T18:29:00Z
const design = (over = {}) => ({
  id: 'orchestrator-desk', page: 'Orchestrator', title: 'Desk', ticket: 'T-389', canvas_url: 'https://claude.ai/artifact/x',
  spec_path: 'docs/designs/T-389-orchestrator-desk-redesign.md', version: 1, lead_status: 'IN_REVIEW', lead_status_at: LEAD_AT, notes: '', ...over,
});
const review = (action, at, over = {}) => ({ at, design_id: 'orchestrator-desk', version: 1, action, comment: 'c', by: 'user', ...over });
const headers = (h) => new Headers(h);
const LOCAL = { host: '127.0.0.1:3000', origin: 'http://127.0.0.1:3000', 'sec-fetch-site': 'same-origin', 'x-forwarded-for': '127.0.0.1' };

describe('checked-in register', () => {
  it('has every design valid, with the three main pages first and their canvases and specs', () => {
    const { designs, problems } = parseRegister(readFileSync(path.join(REPO, 'docs/designs/ux-register.json'), 'utf8'));
    expect(problems).toEqual([]);
    expect(designs.slice(0, 3).map((d) => [d.id, d.page, d.ticket])).toEqual([
      ['orchestrator-desk', 'Orchestrator', 'T-389'],
      ['personal-trades', 'Personal trades', 'T-391'],
      ['market-insight', 'Market insight', 'T-392'],
    ]);
    expect(designs.slice(0, 3).map((d) => d.canvas_url)).toEqual([
      'https://claude.ai/artifact/S8pe2QPzaa9a5KsFyvFJwD',
      'https://claude.ai/artifact/JX7uRkKMjvRQUHjJfvgGua',
      'https://claude.ai/artifact/B2659bXPZMzj7R69cENNyg',
    ]);
    for (const d of designs) {
      expect(d.canvas_url).toMatch(/^https:\/\/claude\.ai\/artifact\/[A-Za-z0-9]+$/);
      expect(d.spec_path).toMatch(/^docs\/designs\/T-\d{3}-[a-z0-9-]+\.md$/);
      expect(Number.isInteger(d.version) && d.version >= 1).toBe(true);
      expect(new Set(designs.map((x) => x.id)).size).toBe(designs.length);
    }
  });

  it('drops entries with an unknown lead_status or a duplicate id, and blanks a spec path outside docs/designs', () => {
    const { designs, problems } = parseRegister(JSON.stringify([
      design({ id: 'a', lead_status: 'APPROVED' }),
      design({ id: 'b', spec_path: '../../etc/passwd.md' }),
      design({ id: 'b' }),
    ]));
    expect(designs.map((d) => d.id)).toEqual(['b']);
    expect(designs[0].spec_path).toBe('');   // the first "b" is kept without its unsafe spec; the duplicate is dropped
    expect(problems).toHaveLength(2);
    expect(parseRegister(JSON.stringify([design({ spec_path: '../x.md' })])).designs[0].spec_path).toBe('');
  });
});

describe('effective status (latest of lead status and the user\'s last decision)', () => {
  it('is the lead status when nobody has reviewed', () => {
    expect(effectiveStatus(design(), [])).toEqual({ status: 'IN_REVIEW', since: LEAD_AT, source: 'lead' });
  });
  it('a later APPROVE, REQUEST_CHANGES or REOPEN wins', () => {
    expect(effectiveStatus(design(), [review('APPROVE', '2026-10-08T10:00:00Z')]).status).toBe('APPROVED');
    expect(effectiveStatus(design(), [review('REQUEST_CHANGES', '2026-10-08T10:00:00Z')]).status).toBe('CHANGES_REQUESTED');
    expect(effectiveStatus(design({ lead_status: 'BUILT' }), [review('REOPEN', '2026-10-08T10:00:00Z')]).status).toBe('REOPENED');
  });
  it('a user decision older than the lead status change does not count', () => {
    // 18:00Z is 23:30 IST, before the lead's 23:59 IST change
    expect(effectiveStatus(design({ lead_status: 'BUILDING' }), [review('APPROVE', '2026-10-07T18:00:00Z')]).status).toBe('BUILDING');
  });
  it('COMMENT never changes the status, and the newest decision wins regardless of file order', () => {
    const reviews = [review('REQUEST_CHANGES', '2026-10-08T12:00:00Z'), review('APPROVE', '2026-10-08T11:00:00Z'), review('COMMENT', '2026-10-08T13:00:00Z')];
    expect(effectiveStatus(design(), reviews)).toEqual({ status: 'CHANGES_REQUESTED', since: '2026-10-08T12:00:00Z', source: 'user' });
  });
  it('ignores reviews of other designs', () => {
    expect(effectiveStatus(design(), [review('APPROVE', '2026-10-08T10:00:00Z', { design_id: 'market-insight' })]).status).toBe('IN_REVIEW');
  });
  it('merges a newest-first history with the lead line', () => {
    const [merged] = mergeDesigns([design()], [review('APPROVE', '2026-10-08T10:00:00Z'), review('COMMENT', '2026-10-08T11:00:00Z')]);
    expect(merged.history.map((h) => `${h.by}:${h.action}`)).toEqual(['user:COMMENT', 'user:APPROVE', 'lead:LEAD_IN_REVIEW']);
    expect(merged.effective.status).toBe('APPROVED');
  });
  it('skips malformed log lines instead of failing', () => {
    const text = `${JSON.stringify(review('APPROVE', '2026-10-08T10:00:00Z'))}\nnot json\n{"action":"DELETE","design_id":"x","at":"2026-10-08T10:00:00Z"}\n\n`;
    const { reviews, skipped } = parseReviewLog(text);
    expect(reviews).toHaveLength(1);
    expect(skipped).toBe(2);
  });
});

describe('review validation', () => {
  const NOW = new Date('2026-10-08T14:00:00Z');
  it('accepts an approve without a comment and stamps server time and by=user', () => {
    const v = validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'APPROVE' }, [design()], [], NOW);
    expect(v).toEqual({ ok: true, entry: { at: '2026-10-08T14:00:00.000Z', design_id: 'orchestrator-desk', version: 1, action: 'APPROVE', comment: '', by: 'user' } });
  });
  it.each(['REQUEST_CHANGES', 'REOPEN', 'COMMENT'])('%s needs a non-empty comment', (action) => {
    const d = design({ lead_status: 'BUILT' });
    expect(validateReview({ design_id: d.id, version: 1, action, comment: '   ' }, [d], [], NOW)).toMatchObject({ ok: false, status: 400 });
  });
  it('REOPEN is refused unless the design is APPROVED or BUILT', () => {
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'REOPEN', comment: 'again' }, [design()], [], NOW)).toMatchObject({ ok: false, status: 409 });
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'REOPEN', comment: 'again' }, [design({ lead_status: 'BUILT' })], [], NOW).ok).toBe(true);
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'REOPEN', comment: 'again' }, [design()], [review('APPROVE', '2026-10-08T10:00:00Z')], NOW).ok).toBe(true);
  });
  it('refuses unknown designs, actions, fields, stale versions and comments over 4000 characters', () => {
    const ds = [design()];
    expect(validateReview({ design_id: 'nope', version: 1, action: 'APPROVE' }, ds, [], NOW)).toMatchObject({ status: 404 });
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'DELETE' }, ds, [], NOW)).toMatchObject({ status: 400 });
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'APPROVE', by: 'lead' }, ds, [], NOW)).toMatchObject({ status: 400 });
    expect(validateReview({ design_id: 'orchestrator-desk', version: 2, action: 'APPROVE' }, ds, [], NOW)).toMatchObject({ status: 409 });
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'COMMENT', comment: 'x'.repeat(4001) }, ds, [], NOW)).toMatchObject({ status: 400 });
    expect(validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'COMMENT', comment: 'x'.repeat(4000) }, ds, [], NOW).ok).toBe(true);
    expect(validateReview([], ds, [], NOW)).toMatchObject({ status: 400 });
  });
  it('keeps comments as plain text (control characters removed, HTML left as literal text)', () => {
    const v = validateReview({ design_id: 'orchestrator-desk', version: 1, action: 'COMMENT', comment: ' <b>bold</b>\u0007\r\nline 2 ' }, [design()], [], NOW);
    expect(v.entry.comment).toBe('<b>bold</b>\nline 2');
  });
});

describe('local-only writes', () => {
  it('allows a page open on this PC', () => {
    expect(localWriteRefusal(headers(LOCAL))).toBeNull();
    expect(localWriteRefusal(headers({ ...LOCAL, host: 'localhost:3000', origin: 'http://localhost:3000', 'x-forwarded-for': '::ffff:127.0.0.1' }))).toBeNull();
  });
  it('refuses anything that came through the LAN gateway, even with loopback Host and Origin', () => {
    expect(localWriteRefusal(headers({ ...LOCAL, 'x-mia-lan-gateway': '1' }))).toMatch(/only on this PC/);
    expect(localWriteRefusal(headers({ ...LOCAL, 'x-mia-lan-gateway': '' }))).toMatch(/only on this PC/);
  });
  it('refuses a LAN Host, a LAN or missing Origin, a cross-site fetch and a non-loopback socket', () => {
    expect(localWriteRefusal(headers({ ...LOCAL, host: '192.168.1.20:3000' }))).toMatch(/host/);
    expect(localWriteRefusal(headers({ ...LOCAL, origin: 'http://192.168.1.20:3000' }))).toMatch(/page on this PC/);
    const { origin, ...noOrigin } = LOCAL;
    expect(origin).toBeTruthy();
    expect(localWriteRefusal(headers(noOrigin))).toMatch(/page on this PC/);
    expect(localWriteRefusal(headers({ ...LOCAL, origin: 'null' }))).toMatch(/page on this PC/);
    expect(localWriteRefusal(headers({ ...LOCAL, 'sec-fetch-site': 'cross-site' }))).toMatch(/cross-site/);
    expect(localWriteRefusal(headers({ ...LOCAL, 'x-forwarded-for': '192.168.1.40' }))).toMatch(/connection/);
    expect(localWriteRefusal(headers({ ...LOCAL, 'x-forwarded-for': '127.0.0.1, 192.168.1.40' }))).toMatch(/connection/);
    const { 'x-forwarded-for': xff, ...noXff } = LOCAL;
    expect(xff).toBeTruthy();
    expect(localWriteRefusal(headers(noXff))).toMatch(/connection/);
  });
});

describe('route handlers (temporary checkout and review log)', () => {
  let root;
  let logFile;
  const env = { ...process.env };
  beforeEach(() => {
    root = mkdtempSync(path.join(tmpdir(), 'ux-designs-'));
    mkdirSync(path.join(root, 'docs/designs'), { recursive: true });
    mkdirSync(path.join(root, 'docs/secret'), { recursive: true });
    writeFileSync(path.join(root, 'docs/designs/ux-register.json'), JSON.stringify({ designs: [
      design(),
      design({ id: 'personal-trades', page: 'Personal trades', spec_path: 'docs/designs/T-391-missing.md' }),
    ] }));
    writeFileSync(path.join(root, 'docs/designs/T-389-orchestrator-desk-redesign.md'), '# Desk\n\nHello **world**.');
    logFile = path.join(root, 'data/ux-reviews.jsonl');
    process.env.MARKETMIND_REPO_ROOT = root;
    process.env.UX_REVIEWS_PATH = logFile;
  });
  afterEach(() => {
    process.env = { ...env };
    rmSync(root, { recursive: true, force: true });
  });
  const post = (body, h = LOCAL) => new Request('http://127.0.0.1:3000/api/ux-designs/reviews', {
    method: 'POST', headers: { 'content-type': 'application/json', ...h }, body: JSON.stringify(body),
  });

  it('GET list merges the register with the log', async () => {
    mkdirSync(path.dirname(logFile), { recursive: true });
    writeFileSync(logFile, `${JSON.stringify(review('APPROVE', '2026-10-08T10:00:00Z'))}\n`);
    const { GET } = await import('../app/api/ux-designs/route.js');
    const data = await (await GET()).json();
    expect(data.designs.map((d) => [d.id, d.effective.status])).toEqual([['orchestrator-desk', 'APPROVED'], ['personal-trades', 'IN_REVIEW']]);
  });

  it('POST appends one JSON line from this PC and refuses the LAN gateway without writing', async () => {
    const { POST } = await import('../app/api/ux-designs/reviews/route.js');
    const refused = await POST(post({ design_id: 'orchestrator-desk', version: 1, action: 'APPROVE' }, { ...LOCAL, 'x-mia-lan-gateway': '1' }));
    expect(refused.status).toBe(403);
    expect(() => readFileSync(logFile, 'utf8')).toThrow();
    const ok = await POST(post({ design_id: 'orchestrator-desk', version: 1, action: 'REQUEST_CHANGES', comment: 'Bigger rows' }));
    expect(ok.status).toBe(201);
    expect((await ok.json()).design.effective.status).toBe('CHANGES_REQUESTED');
    const lines = readFileSync(logFile, 'utf8').trim().split('\n').map((l) => JSON.parse(l));
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({ design_id: 'orchestrator-desk', version: 1, action: 'REQUEST_CHANGES', comment: 'Bigger rows', by: 'user' });
    const reopen = await POST(post({ design_id: 'orchestrator-desk', version: 1, action: 'REOPEN', comment: 'again' }));
    expect(reopen.status).toBe(409);
  });

  it('GET spec returns markdown for a listed path and a clear message for a missing file', async () => {
    const { GET } = await import('../app/api/ux-designs/spec/route.js');
    const found = await GET(new Request('http://127.0.0.1:3000/api/ux-designs/spec?id=orchestrator-desk'));
    expect(found.status).toBe(200);
    expect((await found.json()).markdown).toContain('Hello **world**.');
    const missing = await GET(new Request('http://127.0.0.1:3000/api/ux-designs/spec?id=personal-trades'));
    expect(missing.status).toBe(404);
    expect((await missing.json()).detail).toMatch(/Spec not written yet/);
    const unknown = await GET(new Request('http://127.0.0.1:3000/api/ux-designs/spec?id=..%2F..%2Fetc'));
    expect(unknown.status).toBe(404);
  });

  it('loadSpec never reads a path outside docs/designs, even if handed one', async () => {
    writeFileSync(path.join(root, 'docs/secret/x.md'), 'secret');
    for (const spec_path of ['docs/secret/x.md', 'docs/designs/../secret/x.md', '/etc/passwd', 'docs/designs/sub/x.md']) {
      const r = await loadSpec(root, { spec_path });
      expect(r.status).toBe(404);
      expect(r.markdown).toBeUndefined();
    }
  });
});

describe('page rendering', () => {
  const merged = mergeDesigns([design(), design({ id: 'market-insight', page: 'Market insight', lead_status: 'BUILT' })], []);

  it('teaches the review flow and shows one card per design with text status, canvas link and spec button', () => {
    const html = renderToStaticMarkup(<UxDesignReview initialDesigns={merged} initialLocal={true} />);
    expect(html).toContain('How design review works');
    expect(html).toContain('Claude builds only approved designs');
    expect(html).toContain('Send to Claude');
    expect(html.match(/<article/g)).toHaveLength(2);
    expect(html).toContain('Waiting for your review');
    expect(html).toContain('href="https://claude.ai/artifact/x" target="_blank" rel="noopener noreferrer"');
    expect(html).toContain('Read the spec');
    expect(html).toContain('<h1');
    expect(html).toContain('UX designs');
  });

  it('offers Reopen only for approved or built designs, and no review buttons off this PC', () => {
    expect(actionsFor('IN_REVIEW', true)).toEqual(['APPROVE', 'REQUEST_CHANGES', 'COMMENT']);
    expect(actionsFor('APPROVED', true)).toEqual(['REQUEST_CHANGES', 'REOPEN', 'COMMENT']);
    expect(actionsFor('BUILT', true)).toEqual(['APPROVE', 'REQUEST_CHANGES', 'REOPEN', 'COMMENT']);
    expect(actionsFor('CHANGES_REQUESTED', true)).not.toContain('REOPEN');
    expect(actionsFor('APPROVED', false)).toEqual([]);
    const phone = renderToStaticMarkup(<UxDesignReview initialDesigns={merged} initialLocal={false} />);
    expect(phone).not.toContain('aria-label="Review ');
    expect(renderToStaticMarkup(<UxDesignReview initialDesigns={merged} initialLocal={true} />)).toContain('aria-label="Review Orchestrator"');
    expect(phone).toContain('Reviewing works on the PC only');
  });

  it('renders markdown as text: raw HTML and javascript: links are never live', () => {
    const html = renderToStaticMarkup(<SafeMarkdown text={'# Title\n\n<script>alert(1)</script> and [x](javascript:alert(1)) and [ok](https://nse.com)\n\n| a | b |\n|---|---|\n| 1 | `2` |\n\n- one\n  - two'} />);
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;');
    expect(html).not.toContain('href="javascript');
    expect(html).toContain('href="https://nse.com" target="_blank" rel="noopener noreferrer"');
    expect(html).toContain('<table>');
    expect(html).toContain('<h3>Title</h3>');
    expect(html).toMatch(/<li>one<ul><li>two<\/li><\/ul><\/li>/);
  });

  const T389 = path.join(REPO, 'docs/designs/T-389-orchestrator-desk-redesign.md');
  it.skipIf(!existsSync(T389))('parses the real T-389 spec without losing its tables', () => {
    const text = readFileSync(T389, 'utf8');
    const blocks = parseBlocks(text);
    expect(blocks.filter((b) => b.type === 'table').length).toBeGreaterThan(3);
    expect(blocks[0]).toMatchObject({ type: 'heading', level: 1 });
  });
});
