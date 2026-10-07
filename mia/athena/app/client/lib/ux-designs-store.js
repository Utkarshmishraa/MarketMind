// T-390: file access for the UX design review (server only: route handlers). Logic lives in lib/ux-designs.js.
//   register    <repo>/docs/designs/ux-register.json (git, lead edits)
//   review log  UX_REVIEWS_PATH, default <repo>/mia/athena/data/ux-reviews.jsonl (untracked runtime data, moved by
//               scripts/state_transfer.py with the rest of the checkout's untracked data)
//   specs       <repo>/<spec_path>, only paths in the register that match SPEC_PATH_RE
import { appendFile, mkdir, readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { SPEC_PATH_RE, parseRegister, parseReviewLog } from './ux-designs.js';

export const REGISTER_REL = 'docs/designs/ux-register.json';
export const DEFAULT_REVIEWS_REL = 'mia/athena/data/ux-reviews.jsonl';

/** The MarketMind checkout: the nearest folder above `start` (the client folder at runtime) that holds the register. */
export function findRepoRoot(start = process.cwd(), env = process.env) {
  if (env.MARKETMIND_REPO_ROOT) return path.resolve(env.MARKETMIND_REPO_ROOT);
  let dir = path.resolve(start);
  for (let i = 0; i < 8; i += 1) {
    if (existsSync(path.join(dir, REGISTER_REL))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return path.resolve(start, '../../../..');   // mia/athena/app/client -> repo root
}

export function reviewsPath(root, env = process.env) {
  return env.UX_REVIEWS_PATH ? path.resolve(env.UX_REVIEWS_PATH) : path.join(root, DEFAULT_REVIEWS_REL);
}

export async function loadRegister(root) {
  try {
    return parseRegister(await readFile(path.join(root, REGISTER_REL), 'utf8'));
  } catch (error) {
    return { designs: [], problems: [error?.code === 'ENOENT' ? `${REGISTER_REL} not found` : 'register could not be read'] };
  }
}

export async function loadReviews(file) {
  try {
    return parseReviewLog(await readFile(file, 'utf8'));
  } catch (error) {
    if (error?.code === 'ENOENT') return { reviews: [], skipped: 0 };   // nothing reviewed yet
    throw error;
  }
}

export async function appendReview(file, entry) {
  await mkdir(path.dirname(file), { recursive: true });
  await appendFile(file, `${JSON.stringify(entry)}\n`, { encoding: 'utf8', flag: 'a' });
}

/**
 * Markdown of a design's spec. Returns {status: 200, markdown} | {status: 404, detail}. Only a spec_path that is in
 * the register and matches SPEC_PATH_RE is ever read, and the resolved file must stay inside docs/designs.
 */
export async function loadSpec(root, design) {
  const rel = design?.spec_path || '';
  if (!SPEC_PATH_RE.test(rel)) return { status: 404, detail: 'This design has no spec file listed.' };
  const designsDir = path.resolve(root, 'docs', 'designs');
  const file = path.resolve(root, rel);
  if (path.dirname(file) !== designsDir) return { status: 404, detail: 'This design has no spec file listed.' };
  try {
    return { status: 200, markdown: await readFile(file, 'utf8'), spec_path: rel };
  } catch (error) {
    if (error?.code === 'ENOENT') return { status: 404, detail: `Spec not written yet (${rel}).`, spec_path: rel };
    return { status: 500, detail: 'The spec could not be read.' };
  }
}
