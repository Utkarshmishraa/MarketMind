'use client';
// T-3125 (owner 6 Nov 2026: "these are all strategies right, can we place them in their respective places so we can visit on ui and
// see its result by running again and again with different parameters"): Backtest > My strategies, a card per named setup from one
// list (core/config/my_strategies.yaml) and its saved report and tuning notes (backtest.setup_runs.named_setups, no recompute).
// The status word is the one proof rule's, from the server; the page never decides it. Owner only, like Test a setup.
import {useQuery} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {getJson} from '@/lib/get-json';
import {deskApi} from '@/components/desk/desk-reads';
import {countText, figureText, rText, rangeText, toneOf} from './setup-test';
import own from './SetupTest.module.css';

const LONG_READ = 20000;
const TUNE_PATH = id => `/backtesting?tab=setup-test&card=${encodeURIComponent(id)}`;

function Words({title, rows}) {
  if (!(rows || []).length) return null;
  return <><p className={own.heading}>{title}</p><ul className={own.list}>{rows.map(text => <li key={text}><span className={own.sub}>{text}</span></li>)}</ul></>;
}

/** One named setup: result, sample, status, the way to rerun it, then what tuning found. */
export function NamedCard({card}) {
  const tuning = card.tuning || {};
  const tries = card.tries || {};
  const facts = [
    ...(card.result ? [{key: 'result', label: 'Result', value: rText(card.result.net_r), tone: toneOf(card.result.net_r)}, {key: 'range', label: 'Likely average', value: rangeText(card.result.ci)}] : []),
    ...(card.sample ? [{key: 'sample', label: 'Sample, trades', value: countText(card.sample.trades)}] : []),
    {key: 'status', label: 'Status', value: card.status},
    ...(card.facts || []).filter(f => f.kind !== 'text').map(f => ({key: f.label, label: f.label, value: figureText(f.value, f.kind), tone: f.kind === 'r' || f.kind === 'rupees' ? toneOf(f.value) : undefined})),
  ];
  return <section data-testid="named-setup" data-card={card.id} data-status={card.status}>
    {card.label ? <p className={own.strong} data-testid="named-label">{card.label}</p> : null}
    <p className={own.say} data-testid="named-evidence">{card.evidence}</p>
    <dl className={own.facts}>{facts.map(f => <div key={f.key}><dt>{f.label}</dt><dd data-tone={f.tone} data-testid={`named-${f.key}`}>{f.value}</dd></div>)}</dl>
    {card.result?.words ? <p className={own.say}>{card.result.words}. {card.sample?.words}.</p> : null}
    {(card.facts || []).filter(f => f.kind === 'text').map(f => <p className={own.say} key={f.label}><strong>{f.label}:</strong> {f.value}.</p>)}
    <p className={own.say} data-testid="named-status-why">{card.status}: {card.status_why}</p>
    {card.runs_on ? <p className={own.say}>{card.runs_on}</p> : null}
    {card.last_run ? <p className={own.say} data-testid="named-last-run">Last rerun, {card.last_run.from} to {card.last_run.to}: {card.last_run.top_line}. {card.last_run.verdict}.</p> : <p className={own.say}>Not rerun here yet.</p>}
    <div className={own.row}><a className="ui-btn" data-testid="named-tune" href={TUNE_PATH(card.id)}>Tune or rerun</a></div>
    <details className={own.group} data-testid="named-tuning"><summary>Tuning: {countText((tries.report || 0) + (tries.here || 0))} tries counted</summary>
      <Words title="What was tried" rows={tuning.tried} />
      <Words title="What helped" rows={tuning.helped} />
      <Words title="What did not" rows={tuning.did_not} />
      <p className={own.say} data-testid="named-tries">{countText(tries.report || 0)} in the report, {countText(tries.here || 0)} rerun here under this name. {tuning.tries_words}</p>
    </details>
  </section>;
}

/** The page's cards from one read ({data, error}): which are live on alerts first, then one card per named setup. */
export function namedCards({data, error}) {
  if (error) return [{id: 'named', title: 'Named setups', urgency: 'info', body: <p className={own.say} role="status" data-testid="named-refused">{error}</p>}];
  if (!data) return [{id: 'named', title: 'Named setups', urgency: 'info', body: <p className={own.say} role="status">Loading…</p>}];
  return [
    {id: 'named', title: 'Named setups', urgency: 'info', chip: <Chip tone="dec">RESEARCH</Chip>, body: <section data-testid="named-summary">
      <p className={own.strong} data-testid="named-live-line">{data.line}</p>
      <p className={own.say}>{data.source}. Refreshed {data.refreshed}. A figure here is the saved report's, never worked out again when you open this page.</p></section>},
    ...(data.cards || []).map(card => ({id: `named-${card.id}`, title: card.name, urgency: card.live ? 'watch' : 'info',
      chip: <Chip tone={card.live ? 'act' : 'dec'}>{card.live ? 'LIVE ON ALERTS' : 'RESEARCH'}</Chip>, body: <NamedCard card={card} />})),
  ];
}

export function useNamedSetupCards() {
  const q = useQuery({queryKey: ['setup-test-named'], retry: false, refetchOnWindowFocus: false, queryFn: () => getJson(`${deskApi()}/setup-test/named`, LONG_READ)});
  return namedCards({data: q.data ?? null, error: q.error ? q.error.message || 'unavailable' : ''});
}
