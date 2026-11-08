// One part of a System tab's prepared answer (GET /api/ideas/view/system/<view>) as the cards use it: its body (the
// last good one, also when the newest build failed), whether it failed and why, and its build time; `loading` until the
// view has answered once. Pure (hooks/useSystemView.ts and the tests use it).
export function partOf(q, name) {
  if (q.isPending) return {body: undefined, failed: false, reason: '', at: null, loading: true};
  if (q.isError || !q.data) {
    const why = q.error?.message || 'no answer';
    return {body: null, failed: true, reason: `the System read failed (${why})`, at: null, loading: false};
  }
  const part = q.data.parts?.[name];
  if (!part) return {body: null, failed: true, reason: 'not part of this answer', at: null, loading: false};
  const failed = part.status !== 'AVAILABLE';
  return {body: part.body ?? null, failed, reason: failed ? part.reason || 'not built yet' : '', at: part.built_at, loading: false};
}
