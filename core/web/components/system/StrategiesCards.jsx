'use client';
// The options lane's strategy cards of System › Settings (owner MVP 028, 11 Nov 2026; T-3409: the Strategies tab joined
// Setup), from one prepared read (GET
// /api/ideas/view/system/strategies, part `strategies`, built every 30 s by the ideas service).
//   KPI strip   Lane now (no opportunity / data failure / alerting / market closed) · Alerts · Not alerted · Subscribed
//               · NIFTY regime (strategies-model.js strategyKpis)
//   cards       Lane now (a verdict sentence, why ideas were not alerted with counts, shares and limits) · Collector and coverage (a verdict sentence and five plain facts) · Data freshness · NIFTY
//               regime · Scenarios (each with its switch, maturity, version and settings hash; its decisions in the
//               drawer) · Experimental and approved · Capacity · Research results (labelled post-initial-tuning)
// A block the service could not read says "could not be read" with its reason. Read-only: switching a scenario on or
// off is a settings change (docs/COMMANDS.md); nothing here writes, places, modifies or cancels anything.
import GlanceRows, {GlanceDot} from '@/components/ui/GlanceRows';
import {useSystemView} from '@/hooks/useSystemView';
import {maturityWords, strategyCards, strategyKpis} from './strategies-model';
import {runTitle, scenarioName} from '@/lib/plain-words';
import styles from './SystemScreens.module.css';

function ScenarioDetail({r}) {
  return <dl className={styles.pairs} data-testid="strategy-scenario-detail">
    {[['Name', scenarioName(r.id, r.name)], ['Full name', r.name], ['Maturity', maturityWords(r.maturity)], ['Version', r.version], ['Settings version', r.config_hash],
      ['Switch', r.enabled ? 'On' : 'Off'], ['Regimes', (r.regimes || []).join(', ') || '—'], ['Alert budget', r.budget ?? '—'],
      ...(r.decisions_read ? [['Alerts', r.alerts], ['Not alerted', r.refusals], ['For data', r.data_refusals]] : []),
      ...(r.problem ? [['Unavailable', r.problem]] : [])].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}
    {r.top_reasons?.length ? <div><dt>Top reasons</dt><dd><ul>{r.top_reasons.map(t => <li key={t.text}>{t.text}: {t.count}</li>)}</ul></dd></div> : null}
  </dl>;
}

function ResultsDetail({row}) {
  return <div data-testid="strategy-results-detail"><p className={styles.line}>{row.sentence}</p>
    <ul>{(row.results || []).map(x => <li key={x.name}>{runTitle(x.name)}: {x.trades} trades, net ₹{Number(x.net).toLocaleString('en-IN')}
      {x.pf !== undefined && x.pf !== null ? `, profit factor ${x.pf}` : ''}</li>)}</ul></div>;
}

// T-4244 (owner 19 Nov 2026): the Lane now and Collector and coverage cards are a verdict sentence, a short list of plain
// facts and the technical rows one click away (the shared drawer), told by lane-story.js and collector-story.js
function TechnicalRows({rows}) {
  return <dl className={styles.pairs} data-testid="strategy-technical-detail">
    {rows.map((r, i) => <div key={`${r.label}-${i}`}><dt>{r.label}</dt><dd>{r.value}</dd></div>)}</dl>;
}

function StoryBody({c}) {
  const open = c.detail?.length ? [{key: 'technical', label: c.detailLabel || 'Technical detail', value: 'Open', level: 'info', detail: <TechnicalRows rows={c.detail} />}] : [];
  return <>
    <p className={styles.lead} data-testid={`strategy-lead-${c.id}`}>{c.lead}</p>
    <ul className={styles.facts} aria-label={c.title} data-testid={`strategy-facts-${c.id}`}>
      {c.facts.map(f => <li key={f.key} data-fact={f.key} data-level={f.level}><GlanceDot level={f.level} /><span><b>{f.label}</b> {f.text}</span></li>)}
    </ul>
    <GlanceRows scope={`strategy-${c.id}-detail`} label={`${c.title}: technical detail`} rows={open} />
  </>;
}

function cardOf(c) {
  const rows = c.rows.map(r => (r.scenario ? {...r, detail: <ScenarioDetail r={r.scenario} />}
    : r.results ? {...r, detail: <ResultsDetail row={r} />} : r));
  return {id: `strategy-${c.id}`, title: c.title, urgency: c.urgency, state: c.state, reason: c.reason, count: c.lead ? undefined : c.rows.length || undefined,
    body: c.lead ? <div data-strategy-card={c.id}><StoryBody c={c} /></div> : <div data-strategy-card={c.id}>
      {c.state === 'na' ? <p role="alert" className={styles.line}>{c.reason}</p> : null}
      {c.note ? <p className={styles.muted} data-testid={`strategy-note-${c.id}`}>{c.note}</p> : null}
      {c.empty ? <p role="status" className="ui-state">{c.empty}</p> : null}
      <GlanceRows scope={`strategy-${c.id}`} label={c.title} rows={rows} />
    </div>};
}

/** -> {kpis, cards, top}: the strategies' tiles and cards for System › Settings. */
export function useStrategiesCards() {
  const view = useSystemView('strategies');
  const part = view.part('strategies');
  const body = part.body || null;
  const kpis = strategyKpis(body, {failed: part.failed, reason: part.reason, loading: part.loading});
  const cards = body ? strategyCards(body).map(cardOf) : [];
  const top = part.loading ? <p className="ui-state" role="status">Reading the strategies…</p>
    : part.failed ? <p className="ui-state" role="alert">The strategies could not be read: {part.reason}</p> : null;
  return {kpis, cards, top};
}
