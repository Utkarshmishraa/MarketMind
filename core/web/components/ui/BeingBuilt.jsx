'use client';
// UI refinement section 19 (review of 16 Nov 2026): the new Research tabs (Simulations, Jump risk, Companies) and the
// News tab Insights have their place in the navigation before their pages exist. Until then the tab says plainly that
// it is being built and what it will hold: no figures, no sample data, nothing that could pass for a result.
// The page builders (Research: WP-3, News: WP-2) replace this with the real page. Presentation only.
import PageLayout from './PageLayout';

/** The placeholder pages, by tab: what each will hold and its label (Modelled / AI) once it is built. */
export const BEING_BUILT = Object.freeze({
  simulations: {page: 'Research · Simulations', holds: 'Simulation results: modelled outcomes of your setups and the options lane, each marked Modelled.'},
  'jump-risk': {page: 'Research · Jump risk', holds: 'Gap and event risk across indices and stocks: how far a price could jump at the open or on an event.'},
  companies: {page: 'Research · Companies', holds: 'One place per company: results, filings, your holding review, news and price levels, with a search.'},
  insights: {page: 'News · Insights', holds: 'Themes, sector tone and story clusters from the day’s news, written by the local AI and marked AI.'},
});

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
