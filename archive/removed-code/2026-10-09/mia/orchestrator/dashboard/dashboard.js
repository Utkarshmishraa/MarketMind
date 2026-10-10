// T-370 (D-007), 9 Oct 2026: code REMOVED from mia/orchestrator/dashboard/dashboard.js (archive fragment, not served).
// Why: in fetchAll() `isDemo` was initialised to false and `analysis` to null and nothing ever reassigned them, so the
// DEMO branch below could never run. Restore: paste the blocks back into renderMode() and fetchAll() and pass isDemo.

// --- renderMode(mode, isDemo), demo branch (was dashboard.js:393-400) ---
function renderMode(mode, isDemo) {
  const badge = document.getElementById('mode-badge');
  if (isDemo) {
    badge.textContent = 'DEMO / SIMULATED';
    badge.className = 'mode-badge mode-demo';
    document.getElementById('demo-banner').classList.add('visible');
    return;
  }
  document.getElementById('demo-banner').classList.remove('visible');
  // ... (live branch unchanged, still in dashboard.js)
}

// --- fetchAll(), locals and demo branch (was dashboard.js:430-431 and 453-458) ---
//   let isDemo = false;
//   let analysis = null;
//   ...
//   renderMode(status?.mode, isDemo);
//   ...
//   if (isDemo && analysis) {
//     renderTechnical(analysis.technical, analysis.nifty?.price, analysis.nifty);
//     renderRegime(analysis.regime);
//     renderDirection(analysis.direction);
//     renderSetup(analysis.setup, analysis.setup?.state);
//   } else {
//     ... (the live branch, now unconditional)
//   }
