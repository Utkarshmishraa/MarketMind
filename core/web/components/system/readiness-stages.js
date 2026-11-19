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
 * Spec row S5 (owner 16 Nov 2026): THE one "Ready to trade" verdict of System › Health, read from the server's staged
 * readiness (`overall` of the `readiness` part). The KPI tile and the Session stages card both show this object, so they
 * can never disagree. `body` = the readiness part body (null when not served or not read): then "Not checked", never a
 * verdict of the browser's own. -> {state: 'ready' | 'not-ready' | 'unknown', value, change, tone, stage, help}
 */
export function sessionVerdict(body, {reason = '', cautions = []} = {}) {
  const o = body?.overall;
  if (!o || typeof o.ready !== 'boolean') {
    return {state: 'unknown', value: 'Not checked', change: '', tone: 'act', stage: null,
      help: `Not checked: ${reason || 'the staged readiness was not read'}.`};
  }
  const stages = Array.isArray(body.stages) ? body.stages : [];
  if (o.ready) {
    const watch = stages.filter(s => !s.ok).length;
    // T-3961 (System 17 Nov: 'Ready · every stage ready' beside Trading readiness 'Market data: Collection gap'): a
    // Trading readiness item that is not fine (`cautions`, health-summary.js tradingCautions) makes it "Ready, with care"
    // and names the item, on the tile and the Session stages card alike
    const care = (Array.isArray(cautions) ? cautions : []).filter(c => c && c.name);
    if (care.length) {
      const names = care.map(c => (c.state ? `${c.name} (${c.state})` : c.name)).join(', ');
      return {state: 'ready', value: 'Ready, with care', change: `${care[0].name}${care.length > 1 ? ` +${care.length - 1}` : ''}`, tone: 'act',
        stage: null, help: `${String(o.words || 'Every stage is ready.')} To watch: ${names}.`};
    }
    return {state: 'ready', value: 'Ready', change: watch ? `${watch} to watch` : 'every stage ready', tone: watch ? 'act' : 'ok',
      stage: null, help: String(o.words || 'Every stage is ready.')};
  }
  const stage = stages.find(s => s.id === o.blocked_by) || null;
  const name = stage?.title || 'a stage';
  return {state: 'not-ready', value: 'Not ready', change: name, tone: LEVEL_TONE[o.level] || 'crit', stage: stage ? stage.id : null,
    help: String(o.words || `${name}: not ready`)};
}
