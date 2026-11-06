// T-2116 (owner 29 Oct 2026): the ONE rule of the right alerts rail, for every page and width. It is CLOSED when a page
// loads (layout.json alertsRail.openOnLoad = false; nothing is stored, so no earlier choice keeps it open). It opens
// only from the alert icon in the header; the icon again, Esc, a click outside it or a page change close it.
// Critical alerts are never hidden by a closed rail: the icon shows their count in the critical colour, the shell shows
// the critical notice under the header and the sound / screen-reader announcement work as before.
// Pure: the shell's useReducer and the header icon read it; tests/t2116-rail.test.js checks it.
/** The state a page starts with (never open: owner 29 Oct). The shell passes layout.json alertsRail.openOnLoad, so this
 * core file stays pure (it imports nothing outside ui-core). */
export const railInitial = (openOnLoad = false) => ({open: openOnLoad === true});

/** toggle (the header icon) | open | go (the icon opens it AND takes you to the alerted Desk card, T-1261: the page
 *  change that follows keeps it open) | close | escape | outside (a pointer press outside the rail and the icon) | route. */
export function railReducer(state, action) {
  const type = typeof action === 'string' ? action : action?.type;
  if (type === 'toggle') return {open: !state.open};
  if (type === 'open') return state.open && !state.going ? state : {open: true};
  if (type === 'go') return {open: true, going: true};
  // T-2428: the page change the icon itself asked for (go) is not a reason to close the rail it just opened
  if (type === 'route' && state.going) return {open: true};
  if (type === 'close' || type === 'escape' || type === 'outside' || type === 'route') return state.open ? {open: false} : state;
  return state;
}

/**
 * The header alert icon: `summary` = {open: alerts that need you, critical: of them CRITICAL, state: loading | ok |
 * unreadable}. tone: crit (a critical alert: highlighted), watch (alerts need you), info (none); `count` is the visible
 * number ('' at zero), `label` the full words for screen readers and the tooltip.
 */
export function alertButtonView(summary, expanded = false) {
  const open = Math.max(0, Number(summary?.open) || 0);
  const critical = Math.min(open, Math.max(0, Number(summary?.critical) || 0));
  const state = summary?.state || 'loading';
  const tone = critical ? 'crit' : open ? 'watch' : 'info';
  const words = state === 'loading' ? 'alerts: checking'
    : state === 'unreadable' && !open ? 'alerts not readable yet'
    : open ? `${open} open alert${open === 1 ? '' : 's'}${critical ? `, ${critical} critical` : ''}` : 'no open alert';
  return {open, critical, tone, count: open ? String(open) : '', critText: critical ? String(critical) : '',
    label: `${expanded ? 'Close' : 'Open'} alerts (${words})`, title: `Alerts: ${words}. Click to ${expanded ? 'close' : 'open'} the alert list.`};
}

/** The critical notice under the header: shown while a critical alert waits and the rail is closed. */
export function criticalNotice(summary, railOpen) {
  const critical = Math.max(0, Number(summary?.critical) || 0);
  if (!critical || railOpen) return null;
  const top = summary?.top || null;
  const what = [top?.word, top?.contract].filter(Boolean).join(' · ');
  return {critical, text: `${critical > 1 ? `${critical} critical alerts` : 'Critical alert'}${what ? `: ${what}` : ''}`, line: top?.line || ''};
}

/** T-3092: the banner of an idea's notification while the rail is closed: the newest waiting idea, in the same place as the
 *  critical notice (a critical alert outranks it). */
export function ideaNotice(summary, railOpen) {
  const idea = summary?.idea || null;
  if (!idea || railOpen || Number(summary?.critical) > 0) return null;
  const more = idea.more ? ` · ${idea.more}` : Number(idea.count) > 1 ? ` (+${Number(idea.count) - 1} more)` : '';
  return {text: `${[idea.word, idea.contract].filter(Boolean).join(' · ')}${more}`, line: idea.line || ''};
}
