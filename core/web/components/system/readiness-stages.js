// T-3509 / T-3519: System › Health's "Ready for the session" card, from the server's one staged readiness view
// (core/ideas/system_view/readiness.py, the `readiness` part of the Health view; the morning go / no-go reads the same).
// Services started → Services ready → Kite login verified → Market data stream → Start-up reads → Ready for the session,
// each with its short state and its sentence; each start-up read that is not done with its attempts, last error and
// whether it is retrying or gave up; the optional sources (AI, second Kite account) apart, never blocking.
// Pure: nothing is judged here, only worded and ranked (act now / watch / info).

/** The card's urgency: act when a stage needs fixing now, watch when one is only to watch, info when all are ready. */
export function stagesUrgency(body) {
  const stages = Array.isArray(body?.stages) ? body.stages : [];
  if (stages.some(s => !s.ok && s.level === 'act')) return 'act';
  if (stages.some(s => !s.ok)) return 'watch';
  return 'info';
}

/** One glance row per stage: {key, level, label, value, sentence, lines}. */
export function stageRows(body) {
  return (Array.isArray(body?.stages) ? body.stages : []).map(s => ({
    key: s.id, level: s.ok ? 'info' : (s.level || 'act'), label: s.title, value: s.glance,
    sentence: s.words, lines: Array.isArray(s.lines) ? s.lines : [],
  }));
}

/** The start-up reads that are not done (or were retried), worst first: {key, level, text}. */
export function warmReads(body) {
  const rank = {act: 0, watch: 1, info: 2};
  const out = [];
  for (const svc of Array.isArray(body?.services) ? body.services : []) {
    for (const r of svc.warm?.reads || []) {
      if (r.outcome === 'ok' && !(r.attempts > 1)) continue;
      out.push({key: `${svc.id}-${r.name}`, level: r.level || 'watch', text: `${svc.title}: ${r.name} ${r.words}`});
    }
  }
  return out.sort((a, b) => (rank[a.level] ?? 3) - (rank[b.level] ?? 3));
}

/** Each service's own row of process / ready / start-up reads in plain words. */
export function serviceLines(body) {
  return (Array.isArray(body?.services) ? body.services : []).map(s => {
    const parts = [s.process?.words, s.dependencies ? `ready: ${s.dependencies.words}` : null,
      s.warm ? `start-up reads: ${s.warm.words}` : null].filter(Boolean);
    const bad = [s.process, s.dependencies, s.warm].filter(x => x && !x.ok);
    return {key: s.id, level: bad.some(x => x.level === 'act') ? 'act' : bad.length ? 'watch' : 'info', text: `${s.title}: ${parts.join(' · ')}`};
  });
}

/** The optional sources: {key, level, label, value, sentence}. */
export function optionalRows(body) {
  return (Array.isArray(body?.optional) ? body.optional : []).map(o => ({
    key: o.id, level: o.level === 'info' ? 'info' : 'watch', label: o.title, value: o.glance, sentence: o.words,
  }));
}

const LEVEL_TONE = {act: 'crit', watch: 'act', info: 'ok'};

/**
 * Spec row S5 (owner 16 Nov 2026): the "Ready to trade" words of System › Health. The KPI tile and the Session stages
 * card both show this object, so they can never disagree. `body` = the staged readiness (the `readiness` part body; null
 * when not served or not read: "Not checked", never a verdict of the browser's own). `verdict` = the page's one verdict
 * (health-summary.js healthVerdict, T-3961), which the Safe to trade card words too; without it (no Health summary) the
 * stages alone are read. -> {state: 'ready' | 'not-ready' | 'unknown', value, change, tone, stage, help}
 */
export function sessionVerdict(body, {reason = '', verdict = null} = {}) {
  const o = body?.overall;
  if (!o || typeof o.ready !== 'boolean') {
    return {state: 'unknown', value: 'Not checked', change: '', tone: 'act', stage: null,
      help: `Not checked: ${reason || 'the staged readiness was not read'}.`};
  }
  const stages = Array.isArray(body.stages) ? body.stages : [];
  // T-3961 (live 19 Nov 2026: 'Ready · every stage ready' beside 'Safe to trade? Yes, with care' and 'Needs fixing:
  // Backups 1 failed'): with the page's one verdict (`verdict`, health-summary.js healthVerdict) the tile and the Session
  // stages card say that verdict in their words and name what makes it so; the stages alone decide nothing then
  if (verdict) {
    const names = (Array.isArray(verdict.names) ? verdict.names : []).filter(c => c && c.name);
    const said = names.map(c => (c.state ? `${c.name} (${c.state})` : c.name)).join(', ');
    const first = names.length ? names[0].name : '';   // the tile names the first; its popup (help) lists every one
    const words = String(o.words || (o.ready && stages.every(s => s.ok !== false) ? 'Every stage is ready.' : ''));
    const stage = o.ready ? null : o.blocked_by || null;
    if (verdict.state === 'unknown') {
      return {state: 'unknown', value: 'Not checked', change: '', tone: 'act', stage, help: 'Not checked: the readiness checks were not served.'};
    }
    if (verdict.state === 'no') {
      return {state: 'not-ready', value: 'Not ready', change: first, tone: 'crit', stage,
        help: said ? `Fix first: ${said}.` : 'Fix first: a readiness check needs fixing (the Needs fixing card names it).'};
    }
    if (verdict.state === 'care') {
      return {state: 'ready', value: 'Ready, with care', change: first, tone: 'act', stage, help: [words, said ? `With care: ${said}.` : ''].filter(Boolean).join(' ')};
    }
    return {state: 'ready', value: 'Ready', change: 'every stage ready', tone: 'ok', stage: null, help: words};
  }
  if (o.ready) {
    const watch = stages.filter(s => !s.ok).length;
    return {state: 'ready', value: 'Ready', change: watch ? `${watch} to watch` : 'every stage ready', tone: watch ? 'act' : 'ok',
      stage: null, help: String(o.words || 'Every stage is ready.')};
  }
  const stage = stages.find(s => s.id === o.blocked_by) || null;
  const name = stage?.title || 'a stage';
  return {state: 'not-ready', value: 'Not ready', change: name, tone: LEVEL_TONE[o.level] || 'crit', stage: stage ? stage.id : null,
    help: String(o.words || `${name}: not ready`)};
}
