// T-3801 (owner 17 Nov 2026: "companies page is empty"): the Research › Companies model. Pure; words and figures exactly
// as the ideas service served them (GET /api/ideas/companies[/<symbol>]: the company research store, read-only). Every
// figure names its source document and date; what the local AI read is labelled AI and "needs review" until confirmed;
// links pass the one safe-link rule. Information only, never advice.
import {dayWords} from '@/lib/ist-format.js';
import {safeHttpUrl} from '@/lib/safe-url';

const ITEMS = {revenue: 'Revenue', other_income: 'Other income', cost_of_materials: 'Cost of materials',
  employee_cost: 'Employee cost', other_expenses: 'Other expenses', ebitda: 'EBITDA', depreciation: 'Depreciation',
  ebit: 'EBIT', finance_cost: 'Finance cost', pbt: 'Profit before tax', tax: 'Tax', pat: 'Profit after tax',
  pat_attributable: 'Profit to shareholders', eps_basic: 'EPS (basic)', eps_diluted: 'EPS (diluted)',
  total_debt: 'Total debt', cash: 'Cash', net_worth: 'Net worth', total_assets: 'Total assets', cfo: 'Cash from operations',
  capex: 'Capital spending', shares_outstanding: 'Shares outstanding'};
const PERIOD = {Q: 'quarter', H: 'half year', '9M': 'nine months', FY: 'year', TTM: 'twelve months'};
const ORDER_KIND = {WIN: 'order win', LOI: 'letter of intent', L1: 'lowest bidder', CANCELLATION: 'cancellation',
  AMENDMENT: 'amendment'};
const STATE = {ACCEPTED: 'read', NEEDS_REVIEW: 'needs review', REJECTED: 'rejected', PENDING: 'waiting for the AI'};
// a figure's review state as the server derives it (fundamentals.view.review): an AI figure is never "confirmed"
export const REVIEW = {CONFIRMED: 'confirmed', AI_FOUND_IN_SOURCE: 'AI read, number found in the source; needs review',
  NEEDS_REVIEW: 'needs review', REJECTED: 'rejected'};

/** A stored code in words: the known ones by table, any other with its underscores as spaces, in lower case. */
export const words = (code, table = {}) => table[code] || String(code ?? '').replace(/_/g, ' ').toLowerCase();
const num = v => typeof v === 'number' && Number.isFinite(v);
const grouped = (v, d) => v.toLocaleString('en-IN', {minimumFractionDigits: d, maximumFractionDigits: d});

/** "₹4,512.0 cr", "₹12.30 a share", "1,234 shares", or the reported value and unit when not normalised. */
export function amount(f) {
  if (num(f.value_norm) && f.norm_unit === 'INR_CR') return `₹${grouped(f.value_norm, 1)} cr`;
  if (num(f.value_norm) && f.norm_unit === 'INR_PER_SHARE') return `₹${grouped(f.value_norm, 2)} a share`;
  if (num(f.value_norm) && f.norm_unit === 'SHARES') return `${grouped(f.value_norm, 0)} shares`;
  return num(f.value) ? `${grouped(f.value, 2)} ${words(f.unit)} (${f.currency || 'currency not stated'})` : 'not stated';
}

/** "quarter to Wed 30 Sep, consolidated" */
export const periodWords = f => `${PERIOD[f.period_type] || words(f.period_type)} to ${dayWords(f.period_end)}, ${words(f.basis)}`;

/** {text, href} of a source document: its title (or publisher), date and a safe link (null when not http(s)). */
export function sourceOf(doc) {
  if (!doc) return {text: 'source document not stored', href: null};
  const when = doc.published_at ? dayWords(doc.published_at) : 'date not stated';
  return {text: `${doc.title || doc.publisher || 'document'} (${doc.publisher || 'publisher not stated'}, ${when})`, href: safeHttpUrl(doc.url)};
}

/** The list table rows. */
export function listRows(body, query = '') {
  const q = String(query || '').trim().toUpperCase();
  return (body?.companies || [])
    .filter(c => !q || `${c.nse_symbol || ''} ${c.name || ''}`.toUpperCase().includes(q))
    .map(c => ({key: String(c.company_id), symbol: c.nse_symbol || c.bse_code || '', name: c.name || c.nse_symbol,
      documents: c.documents, facts: c.facts, orders: c.order_events, waiting: c.waiting, news: c.news_documents,
      newest: c.newest ? dayWords(c.newest) : 'nothing stored'}));
}

/** One stored figure as a row: label (item and period), value (amount, state), source; ai = read by the local AI. */
export function factRows(card) {
  return (card?.facts || []).map(f => ({key: `${f.line_item}|${f.period_end}|${f.period_type}|${f.basis}`,
    label: `${words(f.line_item, ITEMS)} · ${periodWords(f)}`,
    value: `${amount(f)}${f.restated ? ' (restated)' : ''} · ${REVIEW[f.review] || words(f.review)}`,
    ai: f.label === 'AI', source: sourceOf(f.document), quote: f.evidence || ''}));
}

/** The calculated ratios: value with its confidence, or what was missing (never a zero for a missing input). */
export function ratioRows(card) {
  return (card?.ratios || []).map(r => ({key: `${r.label}|${r.period_end}`,
    label: `${r.label} · ${PERIOD[r.period_type] || words(r.period_type)} to ${dayWords(r.period_end)}`,
    value: num(r.value) ? `${r.value.toFixed(1)}% (calculated from confirmed figures, confidence ${words(r.confidence)})`
      : `Not calculated: ${(r.missing || []).map(m => words(m, ITEMS)).join(', ') || 'an input is missing'}`}));
}

/** Order announcements: kind, status, value, customer, with their source; ai when the local AI read them. */
export function orderRows(card) {
  return (card?.order_events || []).map((e, i) => ({key: `order-${i}`,
    label: `${words(e.kind, ORDER_KIND)} · ${e.announced_at ? dayWords(e.announced_at) : 'date not stated'}`,
    value: [num(e.value_cr) ? `₹${grouped(e.value_cr, 1)} cr` : 'value not stated', words(e.status),
      e.firm ? 'firm' : 'not firm yet', e.customer ? `customer ${e.customer}` : 'customer not stated',
      REVIEW[e.review] || words(e.review)].join(' · '),
    ai: e.label === 'AI', source: sourceOf(e.document || (e.source_url ? {url: e.source_url, title: 'announcement'} : null)),
    quote: e.evidence || ''}));
}

/** The documents the store holds for the company, newest first, with what became of each. */
export function documentRows(card) {
  return (card?.documents || []).map(d => ({key: `doc-${d.doc_id}`,
    label: `${d.published_at ? dayWords(d.published_at) : 'date not stated'} · ${d.source_id === 'news_stream' ? 'stored news' : words(d.kind)}`,
    source: sourceOf(d), value: STATE[d.extraction_state] || words(d.extraction_state)}));
}

/** The owner's to-do and the refused sources, in words. */
export function setupLines(body) {
  const lines = [...(body?.owner_needs || [])];
  for (const s of body?.sources_disabled || []) {
    lines.push(`${s.source || 'A source'} refused our reader${s.since ? ` on ${dayWords(s.since)}` : ''} (${s.reason}); it stays off until the owner turns it back on.`);
  }
  return lines;
}
