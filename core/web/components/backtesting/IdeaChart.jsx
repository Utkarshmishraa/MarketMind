'use client';
// T-3129 (owner 6 Nov 2026: "charts on the results that ran so user can verify if that crossover actually happened and how long
// before our system detected"): one idea's saved chart of a Test a setup run, on the app's candle chart. The server words the gap
// and the rules (backtest.setup_chart); recorded candles only, up to the idea's time. Research only; never an order.
import Loading from '@/components/ui/Loading';
import {useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';
import CandlesChart from '@/components/market-insight/CandlesChart';
import {getJson} from '@/lib/get-json';
import {deskApi} from '@/lib/desk-shared';
import {chartView, levelsWords, rText, rupeeText, volumeWords} from './setup-test';
import own from './SetupTest.module.css';

const LONG_READ = 20000;

/** The chart and every word with it. */
export function IdeaChartBody({body}) {
  const view = useMemo(() => chartView(body), [body]);
  const out = body.outcome || {};
  return <section data-testid="idea-chart" aria-label={`Chart of ${body.idea}`}>
    <p className={own.strong}>{body.idea}: {body.verdict}</p>
    <p className={own.say}>{body.session}, {body.minutes}-minute candles, {body.average}, idea at {body.time}.</p>
    {body.candles.length ? <CandlesChart candles={view.candles} contractKey={body.id} height={340} volume overlays={view.overlays} lines={view.lines} markers={view.markers} label={`${body.idea}, ${body.minutes}-minute candles up to the idea`} /> : <p className={own.say}>No closed candle was held before this idea.</p>}
    <p className={own.say} data-testid="idea-chart-lines">Lines: {[body.fast?.label, body.slow?.label, ...(body.supertrends || []).map(s => s.label)].filter(Boolean).join(', ')}; in the volume pane, the usual volume for that time of day.</p>
    <p className={own.heading}>The crossover</p>
    <p className={own.say} data-testid="idea-chart-cross">{body.cross?.words}{body.cross?.found && !body.cross.on_chart ? ' That candle is further back than this chart.' : ''}</p>
    <p className={own.heading}>How long before the idea</p>
    <p className={own.say} data-testid="idea-chart-gap">{body.gap?.words}</p>
    <p className={own.heading}>Each rule</p>
    {(body.rules || []).length ? <ul className={own.list} data-testid="idea-chart-rules">{body.rules.map(r => <li key={r.label}><span className={own.head}><span>{r.label}</span><span>{r.state}</span></span>{r.why ? <span className={own.sub}>{r.why}</span> : null}</li>)}</ul> : <p className={own.say}>No rule was read.</p>}
    <p className={own.heading}>Volume</p>
    <p className={own.say} data-testid="idea-chart-volume">{volumeWords(body.volume)}</p>
    <p className={own.heading}>Levels and outcome</p>
    <p className={own.say} data-testid="idea-chart-levels">{levelsWords(body.levels)}</p>
    <p className={own.say} data-testid="idea-chart-outcome">{out.outcome}{out.has_result ? `: ${rText(out.net_r)} · ${rupeeText(out.net_rs)}` : ''}{out.note ? `. ${out.note}` : ''}</p>
    <p className={own.say}>{body.note}</p>
  </section>;
}

export default function IdeaChart({run, idea}) {
  const chart = useQuery({queryKey: ['setup-test-chart', run, idea], retry: false, refetchOnWindowFocus: false, staleTime: Infinity,
    queryFn: () => getJson(`${deskApi()}/setup-test/chart?run=${encodeURIComponent(run)}&idea=${encodeURIComponent(idea)}`, LONG_READ)});
  if (chart.error) return <p className={own.bad} role="status" data-testid="idea-chart-error">{chart.error.message}</p>;
  if (!chart.data) return <Loading label="Loading…" lines={1} />;
  return <IdeaChartBody body={chart.data} />;
}
