// T-390: GET /api/ux-designs/spec?id=<design id> -> the markdown of that design's spec_path. Only a path listed in the
// register and matching ^docs/designs/[A-Za-z0-9._-]+\.md$ is read (lib/ux-designs-store.js loadSpec).
import { NextResponse } from 'next/server';
import { findRepoRoot, loadRegister, loadSpec } from '@/lib/ux-designs-store';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const NO_STORE = { 'Cache-Control': 'no-store' };

export async function GET(request) {
  const id = new URL(request.url).searchParams.get('id') || '';
  const root = findRepoRoot();
  const { designs } = await loadRegister(root);
  const design = designs.find((d) => d.id === id);
  if (!design) return NextResponse.json({ detail: 'No such design in the register.' }, { status: 404, headers: NO_STORE });
  const result = await loadSpec(root, design);
  if (result.status !== 200) {
    return NextResponse.json({ detail: result.detail, spec_path: result.spec_path || design.spec_path }, { status: result.status, headers: NO_STORE });
  }
  return NextResponse.json({ id, spec_path: result.spec_path, markdown: result.markdown }, { headers: NO_STORE });
}
