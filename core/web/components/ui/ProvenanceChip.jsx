// UI refinement X16 (review of 16 Nov 2026): the ONE provenance chip of every card head: Live, Paper, Replay, Modelled,
// Past prices or Demo (lib/ui-core/provenance.js provenanceChip), sentence case, the long label in its tooltip. AI output
// carries the AI chip (AiLabel) instead. Presentation only.
import {provenanceChip} from '@/lib/ui-core/provenance.js';

/** @param {{label?: string | null, context?: string}} props  label = a stored label or a PROVENANCE label */
export default function ProvenanceChip({label = null, context = 'market'} = {}) {
  if (!label) return null;
  const chip = provenanceChip(label, context);
  return <span className="ui-chip" data-tone={chip.key === 'REAL_LIVE' ? 'ok' : 'info'} data-provenance={chip.key} title={chip.title}>{chip.word}</span>;
}

export {ProvenanceChip};
