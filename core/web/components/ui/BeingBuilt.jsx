'use client';
// UI refinement section 19 (review of 16 Nov 2026): a new tab (Research › Simulations; Jump risk and Companies are built,
// T-3801; News › Insights, T-3747) has its place in the navigation before its page exists. Until then the tab says plainly that
// it is being built and what it will hold: no figures, no sample data, nothing that could pass for a result.
// The page builders (Research: WP-3, News: WP-2) replace this with the real page. Presentation only.
import PageLayout from './PageLayout';

/** The placeholder pages, by tab: what each will hold and its label (Modelled / AI) once it is built. */
export const BEING_BUILT = Object.freeze({
  simulations: {page: 'Research · Simulations', holds: 'Simulation results: modelled outcomes of your setups and the options lane, each marked Modelled.'},});

/** The placeholder of one tab (null for a tab that is not a placeholder). */
export default function BeingBuilt({tab}) {
  const p = BEING_BUILT[tab];
  if (!p) return null;
  return (
    <PageLayout label={p.page}>
      <section className="ui-card" data-being-built={tab} aria-label={p.page}>
        <header className="ui-card-head"><h3 className="ui-card-title" data-plain="">Being built</h3>
          <span className="ui-card-right"><span className="ui-chip" data-tone="info">Not ready yet</span></span></header>
        <div className="ui-card-body"><p>{p.holds}</p><p className="ui-state">This page has no data yet. Nothing here is a result.</p></div>
      </section>
    </PageLayout>
  );
}

export {BeingBuilt};
