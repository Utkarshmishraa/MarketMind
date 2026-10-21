export function holdingDecisionReadiness(decision) {
  const explicit = Number(decision?.investmentReadiness?.value);
  if (Number.isFinite(explicit)) return Math.max(0, Math.min(100, explicit));
  const coverage = decision?.evidenceCoverage || [];
  if (!coverage.length) return 0;
  const total = coverage.reduce((sum, layer) => sum + Number(layer?.completion || 0), 0);
  return Math.round(total / coverage.length);
}

export function holdingDecisionTone(recommendation) {
  const key = String(recommendation || '').toUpperCase();
  if (['EXIT', 'ROTATE'].includes(key)) return 'var(--down)';   // T-1070: exit / rotate = bad (orange)
  if (['HOLD_WITH_STOP', 'BOOK_PARTIAL'].includes(key)) return 'var(--act)';
  if (['ADD_AGGRESSIVE', 'ADD_ON_DIPS'].includes(key)) return 'var(--up)';   // add = good (blue)
  return 'var(--info)';
}

export function holdingDecisionMissingLayers(decision) {
  return (decision?.evidenceCoverage || [])
    .filter((layer) => Number(layer?.completion || 0) < 100)
    .map((layer) => layer?.layer)
    .filter(Boolean);
}
