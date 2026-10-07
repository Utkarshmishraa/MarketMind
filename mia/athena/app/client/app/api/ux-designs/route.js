// T-390: GET /api/ux-designs -> the design register merged with this PC's review log (effective status + history).
// Read-only; phones on the home Wi-Fi may read it (the gateway's login still applies).
import { NextResponse } from 'next/server';
import { mergeDesigns } from '@/lib/ux-designs';
import { findRepoRoot, loadRegister, loadReviews, reviewsPath } from '@/lib/ux-designs-store';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const NO_STORE = { 'Cache-Control': 'no-store' };

export async function GET() {
  const root = findRepoRoot();
  const { designs, problems } = await loadRegister(root);
  try {
    const { reviews, skipped } = await loadReviews(reviewsPath(root));
    if (skipped) problems.push(`${skipped} unreadable line(s) in the review log were ignored`);
    return NextResponse.json({ designs: mergeDesigns(designs, reviews), problems }, { headers: NO_STORE });
  } catch {
    return NextResponse.json({ detail: 'The review log could not be read.' }, { status: 500, headers: NO_STORE });
  }
}
