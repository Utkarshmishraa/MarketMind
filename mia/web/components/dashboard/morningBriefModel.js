/** T-1218: a display mapping only; selection and wording live in the premarket-plan read model. */
export function morningBriefView(plan, dashboard = {}) {
  const brief = plan?.morning_brief;
  return {
    brief: brief || null,
    leaders: dashboard.leaders || [],
    laggards: dashboard.laggards || [],
    movers: dashboard.movers || {rising: [], falling: []},
    dashboardSource: dashboard.source || 'Dashboard company quote snapshot',
    dashboardAsOf: dashboard.asOf || null,
    dashboardStale: Boolean(dashboard.stale),
    dashboardReason: dashboard.reason || '',
    loading: Boolean(dashboard.loading),
    planAsOf: plan?.as_of || null,
    planStale: Boolean(plan?.rebuilding),
    planError: dashboard.planError || '',
  };
}
