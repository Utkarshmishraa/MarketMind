// The tabs that say "Being built" until their page lands (components/ui/BeingBuilt.jsx draws them), by tab: what each
// will hold. A plain module, no 'use client': a server page (app/research/page.jsx) reads this list to choose what to
// render, and a server page sees a value exported from a client file as a reference, never the value (T-3957: the list
// lived in BeingBuilt.jsx, so the page's look-up found nothing and Research › Simulations drew the Results tab).
export const BEING_BUILT = Object.freeze({
  simulations: {page: 'Research · Simulations', holds: 'Simulation results: modelled outcomes of your setups and the options lane, each marked Modelled.'},
});
