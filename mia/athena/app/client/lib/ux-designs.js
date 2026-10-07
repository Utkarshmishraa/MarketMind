// T-390: UX design review. Pure logic (no I/O), shared by the route handlers, the page and the tests.
//
// Two sources are merged:
//   - the register, docs/designs/ux-register.json, edited by the lead in git: lead_status DRAFT | IN_REVIEW |
//     BUILDING | BUILT at lead_status_at;
//   - the review log, an append-only JSON-lines file on this PC (runtime data, never in git): the user's APPROVE,
//     REQUEST_CHANGES, REOPEN and COMMENT entries.
// The effective status is whichever of the two happened LATER: the lead's last status change or the user's last
// APPROVE (APPROVED) / REQUEST_CHANGES (CHANGES_REQUESTED) / REOPEN (REOPENED). COMMENT never changes the status.
// On an exact tie of times the user's action wins (it is the explicit act on that version).

export const LEAD_STATUSES = ['DRAFT', 'IN_REVIEW', 'BUILDING', 'BUILT'];
export const REVIEW_ACTIONS = ['APPROVE', 'REQUEST_CHANGES', 'REOPEN', 'COMMENT'];
export const USER_STATUS_FOR = { APPROVE: 'APPROVED', REQUEST_CHANGES: 'CHANGES_REQUESTED', REOPEN: 'REOPENED' };
export const NEEDS_COMMENT = new Set(['REQUEST_CHANGES', 'REOPEN', 'COMMENT']);
export const REOPENABLE = new Set(['APPROVED', 'BUILT']);
export const MAX_COMMENT = 4000;
export const SPEC_PATH_RE = /^docs\/designs\/[A-Za-z0-9._-]+\.md$/;
const ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;

/** Plain-language label and chip shape for every effective status (shape + text, never colour alone). */
export const STATUS_INFO = {
  DRAFT: { label: 'Draft', shape: 'dashed', help: 'Claude is still drawing this design. Nothing to review yet.' },
  IN_REVIEW: { label: 'Waiting for your review', shape: 'circle', help: 'Look at the canvas and the spec, then approve or request changes.' },
  APPROVED: { label: 'Approved', shape: 'check', help: 'You approved this version. Claude may build it.' },
  CHANGES_REQUESTED: { label: 'Changes requested', shape: 'triangle', help: 'Claude revises the design using your comment, then asks again.' },
  REOPENED: { label: 'Reopened', shape: 'diamond', help: 'You reopened this. Claude revisits it before more building.' },
  BUILDING: { label: 'Being built', shape: 'square', help: 'Claude is building the approved design.' },
  BUILT: { label: 'Built', shape: 'filled-square', help: 'Built and released. Check it on the real page; reopen if something is wrong.' },
};

const timeOf = (value) => {
  const t = Date.parse(String(value || ''));
  return Number.isFinite(t) ? t : null;
};

/** Register file text -> {designs, problems}. Accepts a bare list or {designs: [...]}. Invalid entries are dropped. */
export function parseRegister(text) {
  let data;
  try { data = JSON.parse(text); } catch { return { designs: [], problems: ['register is not valid JSON'] }; }
  const list = Array.isArray(data) ? data : Array.isArray(data?.designs) ? data.designs : null;
  if (!list) return { designs: [], problems: ['register has no list of designs'] };
  const problems = [];
  const seen = new Set();
  const designs = [];
  for (const raw of list) {
    const id = String(raw?.id || '');
    if (!ID_RE.test(id) || seen.has(id)) { problems.push(`design "${id || '?'}" skipped: missing or duplicate id`); continue; }
    if (!LEAD_STATUSES.includes(raw.lead_status)) { problems.push(`design ${id} skipped: lead_status must be one of ${LEAD_STATUSES.join(', ')}`); continue; }
    const version = Number(raw.version);
    if (!Number.isInteger(version) || version < 1) { problems.push(`design ${id} skipped: version must be a whole number from 1`); continue; }
    seen.add(id);
    designs.push({
      id,
      page: String(raw.page || ''),
      title: String(raw.title || ''),
      ticket: String(raw.ticket || ''),
      canvas_url: /^https:\/\//.test(String(raw.canvas_url || '')) ? String(raw.canvas_url) : '',
      spec_path: SPEC_PATH_RE.test(String(raw.spec_path || '')) ? String(raw.spec_path) : '',
      version,
      lead_status: raw.lead_status,
      lead_status_at: String(raw.lead_status_at || ''),
      notes: String(raw.notes || ''),
    });
  }
  return { designs, problems };
}

/** Review-log text (JSON lines) -> {reviews, skipped}. Malformed or unknown lines are skipped, never fatal. */
export function parseReviewLog(text) {
  const reviews = [];
  let skipped = 0;
  for (const line of String(text || '').split('\n')) {
    if (!line.trim()) continue;
    try {
      const r = JSON.parse(line);
      if (!REVIEW_ACTIONS.includes(r?.action) || typeof r.design_id !== 'string' || timeOf(r.at) === null) { skipped += 1; continue; }
      reviews.push({
        at: r.at, design_id: r.design_id, version: Number(r.version) || null, action: r.action,
        comment: typeof r.comment === 'string' ? r.comment.slice(0, MAX_COMMENT) : '', by: 'user',
      });
    } catch { skipped += 1; }
  }
  return { reviews, skipped };
}

/** Effective status of one design given its reviews: {status, since, source: 'lead' | 'user'}. */
export function effectiveStatus(design, reviews) {
  const leadAt = timeOf(design.lead_status_at);
  let latest = null;
  for (const r of reviews) {
    if (r.design_id !== design.id || !USER_STATUS_FOR[r.action]) continue;
    const t = timeOf(r.at);
    if (t === null) continue;
    if (!latest || t >= latest.t) latest = { t, r };   // ">=" keeps file order for equal times (last line wins)
  }
  if (latest && (leadAt === null || latest.t >= leadAt)) {
    return { status: USER_STATUS_FOR[latest.r.action], since: latest.r.at, source: 'user' };
  }
  return { status: design.lead_status, since: design.lead_status_at, source: 'lead' };
}

/**
 * Register + review log -> the list the page shows. Each design gets its effective status and a history (newest
 * first) of the lead's current status line and every user entry for it.
 */
export function mergeDesigns(designs, reviews) {
  return designs.map((design) => {
    const own = reviews.filter((r) => r.design_id === design.id);
    const history = [
      ...own.map((r) => ({ at: r.at, by: 'user', action: r.action, version: r.version, comment: r.comment })),
      { at: design.lead_status_at, by: 'lead', action: `LEAD_${design.lead_status}`, version: design.version, comment: '' },
    ].sort((a, b) => (timeOf(b.at) ?? 0) - (timeOf(a.at) ?? 0));
    return { ...design, effective: effectiveStatus(design, reviews), history };
  });
}

/** Plain text only: control characters (except newline and tab) removed, line endings normalised, trimmed. */
export function cleanComment(value) {
  return String(value ?? '').replace(/\r\n?/g, '\n').replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '').trim();
}

/**
 * Validate a POSTed review against the register and the current log.
 * Returns {ok: true, entry} (the exact line to append, `at` from the server clock) or {ok: false, status, detail}.
 */
export function validateReview(body, designs, reviews, now = new Date()) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return { ok: false, status: 400, detail: 'Send a JSON object.' };
  const allowed = new Set(['design_id', 'version', 'action', 'comment']);
  const extra = Object.keys(body).filter((k) => !allowed.has(k));
  if (extra.length) return { ok: false, status: 400, detail: `Unknown field(s): ${extra.join(', ')}.` };
  const design = designs.find((d) => d.id === body.design_id);
  if (!design) return { ok: false, status: 404, detail: 'No such design in the register.' };
  if (!REVIEW_ACTIONS.includes(body.action)) return { ok: false, status: 400, detail: `action must be one of ${REVIEW_ACTIONS.join(', ')}.` };
  if (body.version !== design.version) {
    return { ok: false, status: 409, detail: `This design is now version ${design.version}. Reload the page and review the current version.` };
  }
  if (body.comment !== undefined && typeof body.comment !== 'string') return { ok: false, status: 400, detail: 'comment must be text.' };
  const comment = cleanComment(body.comment);
  if (comment.length > MAX_COMMENT) return { ok: false, status: 400, detail: `Comment is too long (${comment.length} of ${MAX_COMMENT} characters).` };
  if (NEEDS_COMMENT.has(body.action) && !comment) return { ok: false, status: 400, detail: 'Write a comment so Claude knows what to change.' };
  const current = effectiveStatus(design, reviews).status;
  if (body.action === 'REOPEN' && !REOPENABLE.has(current)) {
    return { ok: false, status: 409, detail: `Only an approved or built design can be reopened (this one is ${STATUS_INFO[current]?.label || current}).` };
  }
  if (body.action === 'APPROVE' && current === 'APPROVED') return { ok: false, status: 409, detail: 'This version is already approved.' };
  return {
    ok: true,
    entry: { at: now.toISOString(), design_id: design.id, version: design.version, action: body.action, comment, by: 'user' },
  };
}

// ---- local-only writes ----
// The LAN gateway (scripts/lan-gateway.mjs) marks every phone request with x-mia-lan-gateway and removes any
// X-Forwarded-For, so Next fills X-Forwarded-For with the gateway's own socket address. Writes are therefore refused
// when the gateway mark is present (any value), and otherwise unless every signal says "this PC": Host and Origin
// are loopback names, the browser says same-origin, and the socket address Next recorded is loopback.
const LOOPBACK_NAMES = new Set(['localhost', '127.0.0.1', '[::1]']);
const LOCAL_ONLY_TEXT = 'Design reviews are saved only on this PC. Open MarketMind on the PC (http://127.0.0.1:3000/ux-designs) to approve or comment.';

const hostName = (hostHeader) => {
  const host = String(hostHeader || '').trim().toLowerCase();
  if (host.startsWith('[')) return `${host.split(']')[0]}]`;
  return host.split(':')[0];
};
const isLoopbackAddress = (value) => {
  const a = String(value || '').trim().toLowerCase().replace(/^\[|\]$/g, '');
  return a === '::1' || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(a) || /^::ffff:127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(a);
};

/** null when the write may proceed, otherwise the reason it is refused. `headers` is a Headers-like object. */
export function localWriteRefusal(headers) {
  if (headers.get('x-mia-lan-gateway') !== null) return LOCAL_ONLY_TEXT;
  if (!LOOPBACK_NAMES.has(hostName(headers.get('host')))) return `${LOCAL_ONLY_TEXT} (host is not this PC)`;
  const origin = headers.get('origin');
  let originHost = '';
  try { const u = new URL(origin); originHost = ['http:', 'https:'].includes(u.protocol) ? u.hostname.toLowerCase() : ''; } catch { /* missing or opaque */ }
  if (!LOOPBACK_NAMES.has(originHost)) return `${LOCAL_ONLY_TEXT} (the request did not come from a page on this PC)`;
  const fetchSite = headers.get('sec-fetch-site');
  if (fetchSite !== null && fetchSite !== 'same-origin') return `${LOCAL_ONLY_TEXT} (cross-site request)`;
  const forwarded = String(headers.get('x-forwarded-for') || '').split(',').map((s) => s.trim()).filter(Boolean);
  if (!forwarded.length || !forwarded.every(isLoopbackAddress)) return `${LOCAL_ONLY_TEXT} (the connection is not from this PC)`;
  return null;
}

/** True in the browser when the page itself is open on this PC (same rule as AppShell's localOnly links). */
export const isLocalHostname = (name) => LOOPBACK_NAMES.has(String(name || '').toLowerCase());
