'use client';
// T-3103 (owner 6 Nov 2026: "lets make each parameter configurable and rerunnable on ui ... result in better format for easy
// understanding"): Backtest > Test a setup. The form comes from the server (every parameter, plain label, one line of
// help); a run is a job in the jobs service, one at a time, refused in session; a saved result stays readable. The server
// words the result (backtest.setup_view), so the verdict here is never decided by the page. Research only: this tab
// never changes an alert, and nothing here approves, sizes or places a trade.
// T-3125: ?card=<id> opens with a named setup's settings (Research > My strategies); T-3129: an idea of a run opens its saved chart.
// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): these cards are part of Research › Test (./TestTab),
// beside Test a day; the named setups are one card (./NamedSetups).
import Loading from '@/components/ui/Loading';
import {useEffect, useRef, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {getJson} from '@/lib/get-json';
import {istDateTime} from '@/lib/ist-format';
import {deskApi} from '@/lib/desk-shared';
import {STATE_WORDS, clone, compareChoices, countText, figureText, getAt, heldWords, inUse, isOpen, lineFacts, loosePlaces, numberOf,
  problemFor, rText, rangeText, readAnswer, rupeeText, setAt, toneOf} from './setup-test';
import {useNamedSetupCard} from './NamedSetups';
import IdeaChart from './IdeaChart';
import own from './SetupTest.module.css';

const LONG_READ = 20000;
const post = (path, body) => fetch(`${deskApi()}${path}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

function Facts({line}) {
  return <dl className={own.facts}>{lineFacts(line).map(f => <div key={f.key}><dt>{f.label}</dt><dd data-tone={f.tone}>{f.value}</dd></div>)}</dl>;
}

function Lines({rows}) {
  return <>{rows.map(row => <div key={row.key || row.label}><p className={own.heading}>{row.label}</p><Facts line={row} /></div>)}</>;
}

function Field({field, config, problem, onChange}) {
  const value = getAt(config, field.path);
  const off = !inUse(field, config);
  // T-3636 (owner 15 Nov 2026: a help sentence under every field): the help is the field's tooltip; only a problem shows
  const say = problem ? <span className={own.help} data-testid="setup-field-problem"><strong>{problem.text}</strong></span> : null;
  if (field.kind === 'switch') {
    return <label className={own.field} title={field.help} data-bad={problem ? 'yes' : undefined}>
      <span className={own.check}><input type="checkbox" checked={value === true} onChange={e => onChange(field.path, e.target.checked)} />{field.label}</span>{say}</label>;
  }
  if (field.kind === 'choice') {
    return <label className={own.field} title={field.help} data-off={off ? 'yes' : undefined} data-bad={problem ? 'yes' : undefined}>{field.label}
      <select aria-label={field.label} value={String(value)} onChange={e => {
        const picked = field.choices.find(c => String(c.value) === e.target.value);
        onChange(field.path, picked.value);
      }}>{field.choices.map(c => <option key={String(c.value)} value={String(c.value)}>{c.label}</option>)}</select>{say}</label>;
  }
  if (field.kind === 'pairs') {
    const pairs = Array.isArray(value) ? value : [];
    const change = (i, j, text) => onChange(field.path, pairs.map((pair, k) => (k === i ? pair.map((v, m) => (m === j ? numberOf(text) : v)) : pair)));
    return <div className={own.field} title={field.help} data-bad={problem ? 'yes' : undefined}>{field.label}
      {pairs.map((pair, i) => <span className={own.pair} key={i}>
        <input type="number" aria-label={`Period ${i + 1}`} value={pair[0] ?? ''} onChange={e => change(i, 0, e.target.value)} />
        <input type="number" step="0.5" aria-label={`Multiplier ${i + 1}`} value={pair[1] ?? ''} onChange={e => change(i, 1, e.target.value)} />
        <button type="button" className="ui-btn" onClick={() => onChange(field.path, pairs.filter((_, k) => k !== i))}>Remove</button></span>)}
      <span><button type="button" className="ui-btn" onClick={() => onChange(field.path, [...pairs, [10, 3]])}>Add a Supertrend</button></span>{say}</div>;
  }
  return <label className={own.field} title={field.help} data-off={off ? 'yes' : undefined} data-bad={problem ? 'yes' : undefined}>{field.label}
    <input type="number" aria-label={field.label} min={field.min} max={field.max} step={field.whole ? 1 : 'any'} value={value ?? ''} onChange={e => onChange(field.path, numberOf(e.target.value))} />{say}</label>;
}

const isExtra = group => group.title.startsWith('Extra');
const extraOn = (group, config) => group.fields.some(f => f.kind === 'switch' && getAt(config, f.path) === true);

/** T-3636 (owner 15 Nov 2026: a ~40-field form squeezed into one column): every section is a collapsible group (the
 *  first open, any with a problem open); the extras are one chip list (on / off), and an extra opens only when it is on
 *  or has a problem. */
// UI spec RT3 (16 Nov: "Starting values: the owner's sentence and house values, not tuned or validated." from
// core/backtest/setup_runs.py): the line in plain words; any other served line is shown as sent.
// WP-1: use lib/plain-words.js once the display-name map carries served sentences.
const STARTING_WORDS = {"Starting values: the owner's sentence and house values, not tuned or validated.": 'Starting values: your defaults, not tested.'};
export const startingWords = text => STARTING_WORDS[String(text || '').trim()] || text || '';

export function Groups({groups, config, problems, onChange}) {
  const fields = group => <div className={own.fields}>{group.fields.map(field => <Field key={field.path} field={field} config={config} problem={problemFor(problems, field.path)} onChange={onChange} />)}</div>;
  const bad = group => group.fields.some(f => problemFor(problems, f.path));
  const main = groups.filter(g => !isExtra(g));
  const extras = groups.filter(isExtra);
  return <>
    {main.map((group, i) => <details className={own.group} key={group.title} data-testid="setup-section" open={i === 0 || bad(group) || undefined}>
      <summary>{group.title}</summary>{fields(group)}</details>)}
    {extras.length ? <details className={own.group} data-testid="setup-extras" open={extras.some(g => bad(g)) || undefined}>
      <summary>{`Extras · ${extras.filter(g => extraOn(g, config)).length} on`}</summary>
      <p className={own.chips} data-testid="setup-extra-chips">{extras.map(g => <span key={g.title} className="ui-chip" data-tone={extraOn(g, config) ? 'ok' : 'mute'}
        data-on={extraOn(g, config) ? 'yes' : 'no'}>{g.title.replace(/^Extra:\s*/, '')}</span>)}</p>
      {extras.map(group => <details className={own.group} key={group.title} open={extraOn(group, config) || bad(group) || undefined}>
        <summary>{group.title.replace(/^Extra:\s*/, '')}</summary>{fields(group)}</details>)}
    </details> : null}
  </>;
}

function ChartButton({view, id, onChart}) {
  if (!view.charts || !id || !onChart) return null;
  return <button type="button" className={own.pick} data-testid="setup-open-chart" onClick={() => onChart(id)}>Chart</button>;
}

/** The result as ranked cards, top line and verdict first. ``onChart(ideaId)`` opens an idea's chart. */
export function resultCards(view, onChart = null) {
  const tries = view.tries || {};
  const without = view.robust || {};
  return [
    {id: 'answer', title: 'Result', urgency: 'watch', chip: <Chip tone="dec">Research</Chip>, body: <section data-testid="setup-answer">
      <p className={own.top} data-testid="setup-top-line">{view.top_line}</p>
      <p className={own.strong} data-testid="setup-verdict">{view.verdict?.word}</p>
      <p className={own.say}>{view.verdict?.why}</p>
      <p className={own.say}>{view.from} to {view.to}, {countText(view.sessions)} trading days{view.name ? `, ${view.name}` : ''}.</p>
      <p className={own.strong}>{view.does_not_change_alerts}</p></section>},
    {id: 'warnings', title: 'Read this first', urgency: 'watch', chip: <span data-testid="setup-tries">{countText(tries.total)} tries</span>, body: <ul className={own.warn} data-testid="setup-warnings">
      {(view.warnings || []).map(text => <li key={text}>{text}</li>)}</ul>},
    {id: 'groups', title: 'Qualified against the rest', urgency: 'info', body: <>
      <Lines rows={view.groups || []} />
      <p className={own.heading}>Qualified, under today's rules (walked again on recorded prices)</p><Facts line={view.todays_rules} />
      <p className={own.heading}>Stock ideas that qualified (cash, not options)</p><Facts line={view.stocks} /></>},
    {id: 'sides', title: 'Calls and puts apart', urgency: 'info', body: <Lines rows={view.sides || []} />},
    {id: 'kinds', title: 'Index and stock apart', urgency: 'info', body: <Lines rows={view.kinds || []} />},
    {id: 'without', title: 'Without its best', urgency: 'info', body: <>
      <p className={own.heading}>Without the best day{without.best_day ? ` (${without.best_day})` : ''}</p><Facts line={without.without_best_day} />
      <p className={own.heading}>Without the best idea</p><Facts line={without.without_best_idea} />
      <p className={own.heading}>Without {without.chosen_day}, the day it was chosen after</p><Facts line={without.without_chosen_day} />
      {view.random ? <p className={own.say} data-testid="setup-random">Picked ideas {rText(view.random.picked_mean_r)}; random picks from the same day and side {rText(view.random.random_mean_r)}. Random did as well {Math.round(view.random.share_at_least * 100)}% of the time.</p> : null}</>},
    {id: 'conditions', title: 'What stopped the ideas', urgency: 'info', count: (view.conditions || []).length, body: <ul className={own.list} data-testid="setup-conditions">
      {(view.conditions || []).map(c => <li key={c.label}><span className={own.head}><span>{c.label}</span><span>{countText(c.stopped)} stopped</span></span>
        <span className={own.sub}>{countText(c.alone)} by this alone, {countText(c.passed)} passed, {countText(c.no_data)} no data</span></li>)}</ul>},
    {id: 'ideas', title: 'Ideas that qualified', urgency: 'info', count: (view.ideas || []).length, body: (view.ideas || []).length ? <ul className={own.list} data-testid="setup-ideas">
      {view.ideas.map(idea => <li key={idea.id}><span className={own.head}><span>{idea.idea}</span>
        <span>{idea.has_result ? `${rText(idea.net_r)} · ${rupeeText(idea.net_rs)}` : 'no result'}</span></span>
        <span className={own.sub}>{idea.session} {idea.time || ''}. {idea.outcome}{idea.note ? `. ${idea.note}` : ''} </span><ChartButton view={view} id={idea.id} onChart={onChart} /></li>)}
      {view.ideas_not_shown ? <li className={own.sub}>And {countText(view.ideas_not_shown)} more, not listed.</li> : null}
      {!view.charts ? <li className={own.sub} data-testid="setup-no-charts">This run was saved before charts existed: run it again to open each idea's chart.</li> : null}</ul> : <p className={own.say}>No idea qualified.</p>},
    ...((view.near || []).length ? [{id: 'near', title: 'Did not qualify, closest first', urgency: 'info', count: view.near.length, body: <ul className={own.list} data-testid="setup-near">
      {view.near.map(idea => <li key={idea.id}><span className={own.head}><span>{idea.idea}</span>
        <span>{idea.has_result ? `${rText(idea.net_r)} · ${rupeeText(idea.net_rs)}` : 'no result'}</span></span>
        <span className={own.sub}>{idea.session} {idea.time || ''}. Stopped by {(idea.stopped_by || []).join(', ')}. </span><ChartButton view={view} id={idea.id} onChart={onChart} /></li>)}</ul>}] : []),
    {id: 'winners', title: `Named winners of ${view.winners?.day || 'the day'}`, urgency: 'info', body: !view.winners?.in_range
      ? <p className={own.say}>These dates do not include that day.</p>
      : (view.winners.rows || []).length ? <ul className={own.list} data-testid="setup-winners">{view.winners.rows.map(w => <li key={`${w.idea}${w.time}`}>
        <span className={own.head}><span>{w.idea}</span><span>{w.caught ? 'Caught' : 'Missed'}</span></span>
        <span className={own.sub}>{w.net_r == null ? 'no result' : `${rText(w.net_r)} · ${rupeeText(w.net_rs)}`}{w.stopped_by?.length ? `. Stopped by ${w.stopped_by.join(', ')}` : ''}{w.no_data?.length ? `. No data for ${w.no_data.join(', ')}` : ''} </span><ChartButton view={view} id={w.id} onChart={onChart} /></li>)}</ul>
        : <p className={own.say}>No named winner was entered that day.</p>},
    ...((view.nearby || []).length ? [{id: 'nearby', title: 'Nearby settings', urgency: 'info', count: view.nearby.length, body: <>
      <p className={own.say}>Highest average first. The top row is the luckiest of these tries, not the best setting. Look for neighbours that agree.</p>
      <ul className={own.list} data-testid="setup-nearby">{view.nearby.map(n => <li key={n.settings}><span className={own.head}><span>{n.settings}{n.yours ? ' (yours)' : ''}</span><span>{rText(n.mean_r)}</span></span>
        <span className={own.sub}>{countText(n.qualify)} qualified, {countText(n.priced)} with a result. After spread {rText(n.stress_r)}. Likely average {rangeText(n.ci95)}.</span></li>)}</ul></>}] : []),
  ];
}

export function compareCard(body) {
  return <div data-testid="setup-compare">
    <p className={own.say}>{body.note}</p>
    <p className={own.heading}>What differs in the setup</p>
    {body.same_setup ? <p className={own.say}>Nothing differs: the same setup on the same dates.</p> : body.changed.map(row => <div className={own.pair3} key={row.label}><span>{row.label}</span><span>{row.a}</span><span>{row.b}</span></div>)}
    <p className={own.heading}>Qualified ideas, first run then second</p>
    {body.figures.map(row => <div className={own.pair3} key={row.label}><span>{row.label}</span>
      <span style={{color: row.kind === 'r' || row.kind === 'rupees' ? `var(--${toneOf(row.a) === 'loss' ? 'down' : 'text'})` : undefined}}>{figureText(row.a, row.kind)}</span>
      <span style={{color: row.kind === 'r' || row.kind === 'rupees' ? `var(--${toneOf(row.b) === 'loss' ? 'down' : 'text'})` : undefined}}>{figureText(row.b, row.kind)}</span></div>)}
  </div>;
}

export function runRow(run, onOpen) {
  const when = run.requested_at ? istDateTime(run.requested_at) : '';
  return <li key={run.run_id}><span className={own.head}><span>{run.name || `${run.from} to ${run.to}`}</span><span data-state={run.state}>{STATE_WORDS[run.state] || run.state}</span></span>
    <span className={own.sub}>{when}{run.top_line ? `. ${run.top_line}` : ''}{run.verdict ? `. ${run.verdict}` : ''}{run.error ? `. ${run.error}` : ''} </span>
    {run.state === 'DONE' && onOpen ? <button type="button" className={own.pick} onClick={() => onOpen(run.run_id)}>Open</button> : null}</li>;
}

export const SETUP_HELP = 'Change any parameter of an alert setup and rerun it on recorded ideas. Research only: your live alerts stay as they are.';

/** The Test a setup cards (your setup, run it, its result, past runs, compare, the named setups), for ./TestTab. */
export function useSetupTestCards(card = null) {
  const namedCard = useNamedSetupCard();   // T-3125: the named setups, each with a way to rerun it here (T-3404: one card)
  const client = useQueryClient();
  const form = useQuery({queryKey: ['setup-test-form'], retry: false, refetchOnWindowFocus: false, queryFn: () => getJson(`${deskApi()}/setup-test/form`)});
  const setups = useQuery({queryKey: ['setup-test-setups'], retry: false, refetchOnWindowFocus: false, queryFn: () => getJson(`${deskApi()}/setup-test/setups`)});
  const runs = useQuery({queryKey: ['setup-test-runs'], retry: false, refetchOnWindowFocus: false, queryFn: () => getJson(`${deskApi()}/setup-test/runs`),
    refetchInterval: query => ((query.state.data?.runs || []).some(isOpen) ? 15000 : false)});
  const [edited, setEdited] = useState(null);
  const [dates, setDates] = useState({});
  const [nearby, setNearby] = useState(false);
  const [name, setName] = useState('');
  const [problems, setProblems] = useState([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [opened, setOpened] = useState('');
  const [pair, setPair] = useState({a: '', b: ''});
  const [chartOf, setChartOf] = useState(null);
  const named = useQuery({queryKey: ['setup-test-named'], enabled: Boolean(card), retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/setup-test/named`, LONG_READ)});
  const loadedCard = useRef(null);
  useEffect(() => {   // T-3125: once, when the named setup asked for in the address has arrived
    const found = (named.data?.cards || []).find(c => c.id === card);
    if (!found || loadedCard.current === card) return;
    loadedCard.current = card;
    setEdited(clone(found.config)); setName(found.name); setMessage(`Loaded ${found.name}. Runs under this name count as its tries.`);
  }, [card, named.data]);
  const body = form.data;
  const config = edited || (body ? clone(body.defaults) : null);
  const list = runs.data?.runs || [];
  const finished = compareChoices(list);
  const shown = opened || finished[0]?.run_id || '';
  const result = useQuery({queryKey: ['setup-test-result', shown], enabled: Boolean(shown), retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/setup-test/runs/${encodeURIComponent(shown)}`, LONG_READ)});
  const comparing = pair.a && pair.b && pair.a !== pair.b;
  const compared = useQuery({queryKey: ['setup-test-compare', pair.a, pair.b], enabled: Boolean(comparing), retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/setup-test/compare?a=${encodeURIComponent(pair.a)}&b=${encodeURIComponent(pair.b)}`, LONG_READ)});

  if (form.error) {
    return [{id: 'setup', title: 'Test a setup', urgency: 'info', help: SETUP_HELP, body: <p className={own.say} role="status" data-testid="setup-refused">{form.error.message}</p>}, namedCard];
  }
  const dateFrom = dates.from ?? body?.date_from ?? '';
  const dateTo = dates.to ?? body?.date_to ?? '';
  const held = heldWords(runs.data?.freeze || body?.freeze);
  const running = list.some(isOpen);
  const change = (path, value) => { setEdited(setAt(config, path, value)); setProblems(problems.filter(p => p.path !== path)); };
  const send = async (call, done) => {
    if (busy) return;
    setBusy(true); setMessage(''); setProblems([]);
    try {
      const answer = await readAnswer(await call());
      if (answer.ok) done(answer.data);
      else { setProblems(answer.problems); setMessage(answer.message); }
    } catch (error) { setMessage(`Could not reach the server: ${error.message}`); }
    finally { setBusy(false); }
  };
  const run = () => send(() => post('/setup-test/runs', {config, date_from: dateFrom, date_to: dateTo, nearby, name: name.trim() || null}), () => {
    setMessage('Queued: the jobs worker starts it within a minute.');
    client.invalidateQueries({queryKey: ['setup-test-runs']});
  });
  const save = () => send(() => post('/setup-test/setups', {name, config}), () => {
    setMessage(`Saved as ${name.trim()}.`);
    client.invalidateQueries({queryKey: ['setup-test-setups']});
  });
  const load = picked => {
    const setup = (setups.data?.setups || []).find(s => s.name === picked);
    if (setup) { setEdited(clone(setup.config)); setName(setup.name); setProblems([]); setMessage(`Loaded ${setup.name}.`); }
  };
  const reset = () => { setEdited(clone(body.defaults)); setName(''); setProblems([]); setMessage('Back to the starting values.'); };
  const loose = loosePlaces(problems, body?.groups);

  const cards = [
    {id: 'setup', title: 'Your setup', urgency: 'info',   // UI spec RT2: one column (the form used a third of two)
      help: SETUP_HELP, chip: <Chip tone="dec">Research</Chip>, body: !config ? <Loading label="Loading…" lines={1} /> : <section aria-label="Your setup" data-testid="setup-form">
      <p className={own.strong} data-testid="setup-no-change">{body.does_not_change_alerts}</p>
      <p className={own.say} title={body.starting_values || undefined}>{startingWords(body.starting_values)}</p>
      <div className={own.row}>
        <label>Name <input aria-label="Setup name" value={name} maxLength={60} onChange={e => setName(e.target.value)} /></label>
        <button type="button" className="ui-btn" data-testid="setup-save" disabled={busy || !name.trim()} onClick={save}>Save as named setup</button>
        <label>Load <select aria-label="Load a saved setup" value="" onChange={e => load(e.target.value)} disabled={!(setups.data?.setups || []).length}>
          <option value="">{(setups.data?.setups || []).length ? 'Pick a saved setup' : 'None saved yet'}</option>
          {(setups.data?.setups || []).map(s => <option key={s.name} value={s.name}>{s.name}</option>)}</select></label>
        <button type="button" className="ui-btn" data-testid="setup-reset" onClick={reset}>Reset</button>
      </div>
      <Groups groups={body.groups} config={config} problems={problems} onChange={change} />
    </section>},
    {id: 'setup-run', title: 'Run it', urgency: 'info', body: !config ? null : <section aria-label="Run this setup">
      <div className={own.row}>
        <label>From <input type="date" aria-label="From date" min={body.earliest} value={dateFrom} onChange={e => setDates({...dates, from: e.target.value})} /></label>
        <label>To <input type="date" aria-label="To date" min={body.earliest} value={dateTo} onChange={e => setDates({...dates, to: e.target.value})} /></label>
      </div>
      {['date_from', 'date_to', 'name'].map(path => problemFor(problems, path)).filter(Boolean).map(p => <p className={own.bad} key={p.path}>{p.label}: {p.text}</p>)}
      <label className={own.check} title="Also tries the settings around yours. It takes several times longer, and every one counts as a try."><input type="checkbox" data-testid="setup-nearby-switch" checked={nearby} onChange={e => setNearby(e.target.checked)} />Add nearby settings</label>
      <div className={own.row}><button type="button" className="ui-btn" data-testid="setup-run" disabled={busy || running || Boolean(held)} onClick={run}>▶ Run this setup</button></div>
      {held ? <p className={own.say} role="status" data-testid="setup-held">{held}</p> : null}
      {running ? <p className={own.say} role="status">A run is going; one at a time.</p> : null}
      {message ? <p className={problems.length ? own.bad : own.say} role="status" data-testid="setup-message">{message}</p> : null}
      {loose.length ? <div className={own.bad}><ul>{loose.map(p => <li key={p.path + p.text}>{p.label}: {p.text}</li>)}</ul></div> : null}
      {problems.length ? <div className={own.bad} data-testid="setup-problems"><ul>{problems.map(p => <li key={p.path + p.text}>{p.label}: {p.text}</li>)}</ul></div> : null}
    </section>},
    ...(chartOf && chartOf.run === shown ? [{id: 'chart', title: 'Idea chart', urgency: 'watch', chip: <button type="button" className="ui-btn" onClick={() => setChartOf(null)}>Close</button>,
      body: <IdeaChart run={chartOf.run} idea={chartOf.idea} />}] : []),
    ...(result.data ? resultCards(result.data, idea => setChartOf({run: shown, idea})) : []),
    ...(result.error ? [{id: 'result-error', title: 'Result', urgency: 'info', body: <p className={own.say} role="status">{result.error.message}</p>}] : []),
    // T-3636: Past runs shows once there is a run (or its read failed), Compare once two runs have finished: no empty boxes
    ...(list.length || runs.error ? [{id: 'setup-runs', title: 'Past runs', urgency: 'info', count: list.length, body: <>
      {list.length ? <ul className={own.list} data-testid="setup-runs">{list.map(item => runRow(item, setOpened))}</ul> : null}
      {runs.error ? <p className={own.bad} role="status">{runs.error.message}</p> : null}</>}] : []),
    ...(finished.length < 2 ? [] : [{id: 'setup-compare', title: 'Compare two runs', urgency: 'info', body: <>
      <div className={own.row}>{['a', 'b'].map((side, i) => <label key={side}>{i ? 'Second' : 'First'} <select aria-label={i ? 'Second run' : 'First run'} value={pair[side]} onChange={e => setPair({...pair, [side]: e.target.value})}>
        <option value="">Pick a run</option>{finished.map(item => <option key={item.run_id} value={item.run_id}>{item.name || `${item.from} to ${item.to}`} · {istDateTime(item.requested_at)}</option>)}</select></label>)}</div>
      {compared.error ? <p className={own.bad} role="status">{compared.error.message}</p> : null}
      {comparing && compared.data ? compareCard(compared.data) : null}</>}]),
  ];
  return [...cards, namedCard];
}
