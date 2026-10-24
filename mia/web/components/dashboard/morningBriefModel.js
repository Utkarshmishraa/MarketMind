/** T-1218: a display mapping only; selection and wording live in the premarket-plan read model. */
export function calendarSummary(events) {
  if (!Array.isArray(events?.items)) return {kind: 'unavailable', text: `Not available (${events?.reason || 'event list not held'})`};
  if (!events.items.length) return {kind: 'empty', text: 'No market events listed for today'};
  return {kind: 'listed', text: ''};
}

export function morningBriefView(plan, dashboard = {}) {
  const brief = plan?.morning_brief;
  return {
    brief: brief || null,
    calendar: calendarSummary(brief?.events),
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
