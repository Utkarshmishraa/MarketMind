'use client';
// T-3404 (owner 12 Nov 2026: "club backtesting multiple pages ... so user dont have to navigate 6 different screens";
// "consolidate similar details into one"): Research › Results, one page in place of Idea types, My strategies and Rules.
// One card per kind of detail, act / watch / info first:
//   Winning now        (act)   the options lane under the stress model, idea types with an edge, the experimental scenarios
//   Strategies and rules (act/watch) T-3426: every setup and research rule in one stable order, each with its on / off switch
//   My strategies      (watch) one table row per live setup; a name opens its whole record (was one card per setup)
//   Idea types         (info)  every idea type graded after costs; a row opens its rules, curve and live record
//   The day against your trades (info) the last closed session, paper against your own trades
//   Research rules     (info)  last night, fired today, by market type and every rule line (was three cards)
// Three prepared reads (families, my-strategies, research-rules: GET /api/ideas/backtest/view/<part>) and System ›
// Strategies for the options lane. The run line and the one Details drawer are on top. Old addresses land here with
// #my-strategies or #research-rules (./backtest-routes). Research and modelled figures, labelled; nothing here approves,
// sizes or places a trade.
import {useQueryClient} from '@tanstack/react-query';
import {PageLayout} from '@/components/ui';
import {useSystemView} from '@/hooks/useSystemView';
import {familyRows} from './view-model';
import {VIEW_KEY, useBacktestView} from './use-backtest-view';
import {switchesCard} from './StrategySwitches';
import {RunHeader} from './RunHeader';
import {OpenOnLoad, familiesCard, winningCard} from './FamiliesTab';
import {dayCard, myStrategiesCard} from './MyStrategyCards';
import {researchCard} from './ResearchRulesCard';
import {useCardAnchor} from '@/components/ui/card-anchor';
import own from './BacktestScreens.module.css';

/** The Results cards in reading order (act, watch, info) from the three reads and the options lane read. */
export function resultsCards({families, mine, research, lane, onSwitched}) {
  const rows = familyRows(families.data?.families, families.data?.run?.backtest?.finished_at);
  const winning = winningCard({rows, strategies: lane.body || null, strategiesFailed: lane.failed ? lane.reason || 'no answer' : '', loading: families.isPending});
  const day = !mine.isError && mine.data?.my_strategies ? [dayCard(mine.data.my_day)] : [];
  // the day (one column) sits beside the research rules (two columns), so neither stretches over an empty column
  return {rows, cards: [...(winning ? [winning] : []), switchesCard(mine, onSwitched), myStrategiesCard(mine), familiesCard(families, rows), ...day, researchCard(research)]};
}

export default function ResultsTab({openKey = null}) {
  const families = useBacktestView('families');
  const mine = useBacktestView('my-strategies');
  const research = useBacktestView('research-rules');
  const lane = useSystemView('strategies').part('strategies');
  const client = useQueryClient();
  const onSwitched = () => client.invalidateQueries({queryKey: VIEW_KEY('my-strategies')});
  const {rows, cards} = resultsCards({families, mine, research, lane, onSwitched});
  useCardAnchor(!mine.isPending && !research.isPending);
  return <main className={own.screen} data-page="backtest-results" data-testid="backtest-results">
    <h1 className="ui-sr">Research · Results</h1>
    <PageLayout label="Research · Results" top={<><RunHeader view={families.data} error={families.error?.message} /><OpenOnLoad openKey={openKey} rows={rows} view={families.data} /></>}
      cards={cards} fill />
  </main>;
}
