// T-1402: the Dashboard is the one-layout template now: its card grid draws in the browser (after mount), so a static
// render of the page shows the frame only. The content tests render what the page shows in one piece instead: every KPI
// (label, value or reason, unit, change, its help as the "why"), every card (title, chip, body, "more", drawer detail,
// footer) and the research drawer when a company is open. Presentation of the same functions the page uses.
import {dashboardCards, indexBlockCards} from '../components/dashboard/Dashboard.jsx';
import {dashboardKpis} from '../components/dashboard/template.js';
import ResearchDrawer from '../components/dashboard/ResearchDrawer.jsx';

export function DashboardPrint({view, ui, set, universe, now, sparks = {}}) {
  const kpis = dashboardKpis(view);
  // T-3799: the index block (the chosen index's day, moves, sectors and heatmap) first, then the grid cards, as the page
  const block = indexBlockCards({view, ui, set, universe, sparks, now});
  const cards = [...block, ...dashboardCards({view, ui, set, universe, sparks}).filter(c => !block.some(b => b.id === c.id))];
  return <main data-page="dashboard" data-phase={view.phase.id}>
    {kpis.map(k => <section key={k.id} data-kpi={k.id} aria-label={`Why: ${k.label}`} title={k.help}>{k.label} {k.value ?? k.reason ?? ''} {k.unit || ''} {k.change || ''}{k.detail || null}</section>)}
    {cards.map(c => <article key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.chip || null}{c.body}{c.full || null}{c.detail || null}{c.footer || null}</article>)}
    {ui?.research ? <ResearchDrawer symbol={ui.research} item={universe.items.find(i => i.symbol === ui.research)} indexName={universe.name} now={now} onClose={() => {}} /> : null}
  </main>;
}
