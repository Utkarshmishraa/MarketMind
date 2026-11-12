'use client';
// System › Strategies (owner MVP 028, 11 Nov 2026): the options lane's strategies from one prepared read (GET
// /api/ideas/view/system/strategies, part `strategies`, built every 30 s by the ideas service).
//   KPI strip   Lane now (no opportunity / data failure / alerting / market closed) · Alerts · Not alerted · Subscribed
//               · NIFTY regime (strategies-model.js strategyKpis)
//   cards       Lane now (the verdict and the top refusal reasons) · Collector and coverage · Data freshness · NIFTY
//               regime · Scenarios (each with its switch, maturity, version and settings hash; its decisions in the
//               drawer) · Experimental and approved · Capacity · Research results (labelled post-initial-tuning)
// A block the service could not read says "could not be read" with its reason. Read-only: switching a scenario on or
// off is a settings change (docs/COMMANDS.md); nothing here writes, places, modifies or cancels anything.
import {PageLayout} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {useSystemView} from '@/hooks/useSystemView';
import {byUrgency} from '@/lib/urgency';
import {strategyCards, strategyKpis} from './strategies-model';
import styles from './SystemScreens.module.css';

function ScenarioDetail({r}) {
  return <dl className={styles.pairs} data-testid="strategy-scenario-detail">
    {[['Name', r.name], ['Kind', r.engine], ['Maturity', r.maturity], ['Version', r.version], ['Settings hash', r.config_hash],
      ['Switch', r.enabled ? 'On' : 'Off'], ['Regimes', (r.regimes || []).join(', ') || '—'], ['Alert budget', r.budget ?? '—'],
      ...(r.decisions_read ? [['Alerts', r.alerts], ['Not alerted', r.refusals], ['For data', r.data_refusals]] : []),
      ...(r.problem ? [['Unavailable', r.problem]] : [])].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}
    {r.top_reasons?.length ? <div><dt>Top reasons</dt><dd><ul>{r.top_reasons.map(t => <li key={t.text}>{t.text}: {t.count}</li>)}</ul></dd></div> : null}
  </dl>;
}

function ResultsDetail({row}) {
  return <div data-testid="strategy-results-detail"><p className={styles.line}>{row.sentence}</p>
    <ul>{(row.results || []).map(x => <li key={x.name}>{x.name}: {x.trades} trades, net ₹{Number(x.net).toLocaleString('en-IN')}
      {x.pf !== undefined && x.pf !== null ? `, profit factor ${x.pf}` : ''}</li>)}</ul></div>;
}

function cardOf(c) {
  const rows = c.rows.map(r => (r.scenario ? {...r, detail: <ScenarioDetail r={r.scenario} />}
    : r.results ? {...r, detail: <ResultsDetail row={r} />} : r));
  return {id: `strategy-${c.id}`, title: c.title, urgency: c.urgency, state: c.state, reason: c.reason, count: c.rows.length || undefined,
    body: <div data-strategy-card={c.id}>
      {c.state === 'na' ? <p role="alert" className={styles.line}>{c.reason}</p> : null}
      {c.note ? <p className={styles.muted} data-testid={`strategy-note-${c.id}`}>{c.note}</p> : null}
      {c.empty ? <p role="status" className="ui-state">{c.empty}</p> : null}
      <GlanceRows scope={`strategy-${c.id}`} label={c.title} rows={rows} />
    </div>};
}

export default function StrategiesView() {
  const view = useSystemView('strategies');
  const part = view.part('strategies');
  const body = part.body || null;
  const kpis = strategyKpis(body, {failed: part.failed, reason: part.reason, loading: part.loading});
  const cards = body ? strategyCards(body).map(cardOf) : [];
  const top = part.loading ? <p className="ui-state" role="status">Reading the strategies…</p>
    : part.failed ? <p className="ui-state" role="alert">The strategies could not be read: {part.reason}</p> : null;
  return <main className={styles.screen} data-page="system-strategies" data-system-view="strategies">
    <h1 className="ui-sr">System · Strategies</h1>
    <PageLayout label="System · Strategies" kpis={kpis} cards={byUrgency(cards, c => c.urgency)} top={top} />
  </main>;
}
