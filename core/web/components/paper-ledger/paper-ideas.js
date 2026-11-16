// Owner 16 Nov 2026: the Paper page's experimental paper table and lane paper rows (./PaperIdeas.jsx), pure, from the
// served Ideas view rows (core/ideas/desk_view.py experimental_row: producer, template, paper {state, pnl, reason}; a
// lane source in paper mode: status "Paper"). Words only; no figure is computed except the sign of a served result.
import {amount} from '@/components/trades/trades-words';

/** The line every lane paper row is labelled with (= core/ideas/ideas/paper_only.py LANE_REASON). */
export const LANE_PAPER_LINE = 'Paper: this rule is being measured before it alerts';
const KIND = {hedges: 'Hedge for your holdings', sells: 'Option sell'};

const rowsOf = body => (Array.isArray(body?.rows) ? body.rows.filter(Boolean) : []);

/** -> {experimental: [{key, label, kind, state, pnl, pnlValue}], lane: [{key, label, status, numbers}]} */
export function paperIdeaRows(body) {
  const rows = rowsOf(body);
  const experimental = rows.filter(r => r.experimental === true).map(r => {
    const p = r.paper && typeof r.paper === 'object' ? r.paper : null;
    const pnl = typeof p?.pnl === 'number' && Number.isFinite(p.pnl) ? p.pnl : null;
    return {key: r.key, label: r.label, kind: KIND[r.producer] || 'Experimental idea',
      state: !p ? 'Not on paper yet' : p.state === 'closed' ? `Closed${p.reason ? `: ${p.reason}` : ''}` : 'Open',
      pnl: pnl === null ? (p ? 'not marked yet' : '—') : amount(pnl), pnlValue: pnl};
  });
  const lane = rows.filter(r => r.status === 'Paper' && r.experimental !== true).map(r => ({key: r.key, label: r.label,
    status: LANE_PAPER_LINE, numbers: (Array.isArray(r.numbers) ? r.numbers : []).filter(n => n && n.value).map(n => `${n.name} ${n.value}`).join(' · ') || '—'}));
  return {experimental, lane};
}
