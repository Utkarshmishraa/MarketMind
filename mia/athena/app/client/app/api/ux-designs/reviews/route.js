// T-390: POST /api/ux-designs/reviews -> append one APPROVE | REQUEST_CHANGES | REOPEN | COMMENT line to the review
// log. LOCAL ONLY: refused for anything that did not come from a page open on this PC (lib/ux-designs.js
// localWriteRefusal: LAN-gateway mark, Host, Origin, Sec-Fetch-Site and the socket address Next recorded). This sits
// on top of the middleware's T-214 cross-site guard and T-290 phone read-only rule. No credentials are involved.
import { NextResponse } from 'next/server';
import { localWriteRefusal, mergeDesigns, validateReview } from '@/lib/ux-designs';
import { appendReview, findRepoRoot, loadRegister, loadReviews, reviewsPath } from '@/lib/ux-designs-store';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const NO_STORE = { 'Cache-Control': 'no-store' };
const MAX_BODY = 16 * 1024;
const fail = (status, detail) => NextResponse.json({ detail }, { status, headers: NO_STORE });

export async function POST(request) {
  const refusal = localWriteRefusal(request.headers);
  if (refusal) return fail(403, refusal);
  if (!String(request.headers.get('content-type') || '').toLowerCase().startsWith('application/json')) {
    return fail(415, 'Send the review as JSON.');
  }
  const text = await request.text();
  if (text.length > MAX_BODY) return fail(413, 'The review is too large.');
  let body;
  try { body = JSON.parse(text); } catch { return fail(400, 'The review is not valid JSON.'); }

  const root = findRepoRoot();
  const file = reviewsPath(root);
  const { designs } = await loadRegister(root);
  let reviews;
  try { ({ reviews } = await loadReviews(file)); } catch { return fail(500, 'The review log could not be read.'); }
  const verdict = validateReview(body, designs, reviews);
  if (!verdict.ok) return fail(verdict.status, verdict.detail);
  try { await appendReview(file, verdict.entry); } catch { return fail(500, 'The review could not be saved.'); }
  const design = mergeDesigns(designs, [...reviews, verdict.entry]).find((d) => d.id === verdict.entry.design_id);
  return NextResponse.json({ saved: verdict.entry, design }, { status: 201, headers: NO_STORE });
}
