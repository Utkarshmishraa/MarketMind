const COVERAGE_LABELS = {
  available: 'Complete',
  pending_data: 'Pending data',
  unavailable: 'Unavailable',
  coming_soon: 'Coming soon',
  not_wired: 'Pending data',
  not_calibrated: 'Coming soon',
};

export function coverageDisplayStatus(layer) {
  if (layer?.displayStatus) return layer.displayStatus;
  return COVERAGE_LABELS[String(layer?.status || '')] || 'Pending data';
}

