'use client';
// T-3404 (owner 12 Nov 2026: "club backtesting multiple pages ... so user dont have to navigate 6 different screens";
// "consolidate similar details into one"): Research › Results, one page in place of Idea types, My strategies and Rules.
// One card per kind of detail, act / watch / info first:
//   What works so far  T-4333: every stored strategy result ranked best first, with R, R-squared, Kelly and Monte Carlo (and Other scenarios tested)
//   Winning now        (act)   the options lane under the stress model, idea types with an edge, the experimental scenarios
//   Summary            T-3635: the page in numbers, first
//   My strategies      (act/watch) one compact row per live setup with its Monitoring switch; a name opens its record
//   Research rules by family (watch/info) T-3635: one row per rule, stocks / index cells, fast variants nested, ungraded counted
//   Idea types         (info)  every idea type graded after costs; a row opens its rules, curve and live record
//   The day against your trades (info) the last closed session, paper against your own trades
//   Research rules     (info)  last night, fired today, by market type and every rule line (was three cards)
//   Research notebook  (info)  T-3774: every rule tested or waiting, searched: window, costs, result, grade, what comes next
// Three prepared reads (families, my-strategies, research-rules: GET /api/ideas/backtest/view/<part>) and System ›
// Strategies for the options lane. The run line and the one Details drawer are on top. Old addresses land here with
// #my-strategies or #research-rules (./backtest-routes). Research and modelled figures, labelled; nothing here approves,
// sizes or places a trade.
import {useQueryClient} from '@tanstack/react-query';
import {PageLayout} from '@/components/ui';
import {useSystemView} from '@/hooks/useSystemView';
import {familyRows} from './view-model';
import {VIEW_KEY, useBacktestView} from './use-backtest-view';
import {ruleFamiliesCard, summaryKpis} from './ResearchFamilies';
import {RunHeader} from './RunHeader';
import {OpenOnLoad, familiesCard, winningCard} from './FamiliesTab';
import {dayCard, myStrategiesCard} from './MyStrategyCards';
import {researchCard} from './ResearchRulesCard';
import {notebookCard} from './NotebookCard';
import {otherScenariosCard, worksCard} from './WorksCard';
import {useCardAnchor} from '@/components/ui/card-anchor';
import own from './BacktestScreens.module.css';

/** The Results cards in reading order (act, watch, info) from the three reads and the options lane read. */
export function resultsCards({families, mine, research, lane, onSwitched, notebook = null, works = null}) {
  const rows = familyRows(families.data?.families, families.data?.run?.backtest?.finished_at);
  const winning = winningCard({rows, strategies: lane.body || null, strategiesFailed: lane.failed ? lane.reason || 'no answer' : '', loading: families.isPending});
  const day = !mine.isError && mine.data?.my_strategies ? [dayCard(mine.data.my_day)] : [];
  // T-3663: each card's w is the columns it would like; the grid's one packing rule (layout.json grid) caps it and draws a
  // wide card one column wide where it would leave a hole under the short Summary, so the columns pack like System's
  return {rows, kpis: summaryKpis({mine, research, families}), cards: [...(works ? [worksCard(works)] : []), myStrategiesCard(mine, onSwitched), ...(winning ? [winning] : []),
    ruleFamiliesCard(mine), ...day, familiesCard(families, rows), ...(works ? [otherScenariosCard(works)].filter(Boolean) : []), researchCard(research), ...(notebook ? [notebookCard(notebook)] : [])]};
}

export default function ResultsTab({openKey = null}) {
  const families = useBacktestView('families');
  const mine = useBacktestView('my-strategies');
  const research = useBacktestView('research-rules');
  const notebook = useBacktestView('notebook');   // T-3774
  const works = useBacktestView('works');   // T-4333: What works so far
  const lane = useSystemView('strategies').part('strategies');
  const client = useQueryClient();
  const onSwitched = () => client.invalidateQueries({queryKey: VIEW_KEY('my-strategies')});
  const {rows, cards, kpis} = resultsCards({families, mine, research, lane, onSwitched, notebook, works});
  useCardAnchor(!mine.isPending && !research.isPending);
  return <main className={own.screen} data-page="backtest-results" data-testid="backtest-results">
    <h1 className="ui-sr">Research · Results</h1>
    <PageLayout label="Research · Results" kpis={kpis} top={<><RunHeader view={families.data} error={families.error?.message} /><OpenOnLoad openKey={openKey} rows={rows} view={families.data} /></>}
      cards={cards} />
  </main>;
}
