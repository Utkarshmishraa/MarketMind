export function marketInsightContextDto(context) {
  const quality = context?.option_quality || {};
  const schedule = context?.schedule || {};
  return {
    stale_after_seconds: context?.stale_after_seconds ?? null,
    stale_source: context?.stale_source ?? null,
    live_sources: Array.isArray(context?.live_sources) ? context.live_sources : null,
    near_wall_pct: context?.near_wall_pct ?? null,
    atm_strikes_each_side: context?.atm_strikes_each_side ?? null,
    option_quality: {
      max_bid_ask_spread_percent: quality.max_bid_ask_spread_percent ?? null,
      min_option_volume: quality.min_option_volume ?? null,
      min_option_oi: quality.min_option_oi ?? null,
      source: quality.source ?? null,
    },
    holidays: Array.isArray(context?.holidays) ? context.holidays : null,
    holidays_year: context?.holidays_year ?? null,
    holidays_verified_on: context?.holidays_verified_on ?? null,
    holiday_source: context?.holiday_source ?? null,
    schedule: {
      era: schedule.era ?? null,
      index_frozen: schedule.index_frozen ?? null,
      fo_continuous: schedule.fo_continuous ?? null,
      expiry_instant: schedule.expiry_instant ?? null,
      source: schedule.source ?? null,
    },
    problems: Array.isArray(context?.problems) ? context.problems : [],
  };
}
