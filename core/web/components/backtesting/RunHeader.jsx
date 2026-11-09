'use client';
// T-3273: tonight's run in one line at the top of every Backtest tab (the nightly backtest and the research rules), the
// parts the server could not read with their reason, and the one Details drawer (./DetailsDrawer, loaded when opened).
import dynamic from 'next/dynamic';
import {Chip, useDrawer} from '@/components/ui';
import {runLine, unreadable} from './view-model';
import {useBacktestView} from './use-backtest-view';
import own from './BacktestScreens.module.css';

const DetailsBody = dynamic(() => import('./DetailsDrawer'), {loading: function DetailsLoading() { return <p role="status">Loading details…</p>; }});

/** Tonight's run in one line, the parts that could not be read, and the Details drawer button. */
export function RunHeader({view, error}) {
  const drawer = useDrawer();
  const line = error ? {word: 'Check', tone: 'act', text: `Could not be read: ${error}`, title: ''} : runLine(view?.run);
  const bad = unreadable(view?.parts);
  return <div className={own.runBar} data-testid="backtest-run">
    <span className={own.runWord}><Chip tone={line.tone}>{line.word}</Chip></span>
    <span className={own.runText} title={line.title || undefined} data-testid="backtest-run-line">{line.text}</span>
    {bad.map(p => <span key={p.key} className={own.unread} data-testid="backtest-unreadable" title={p.reason}>{p.label}: could not be read ({p.reason})</span>)}
    <button type="button" className="ui-btn" data-testid="backtest-details" aria-haspopup="dialog"
      onClick={() => drawer.open({id: 'backtest-details', title: 'Backtest details', size: 'wide', body: <DetailsBody />})}>Details</button>
  </div>;
}

/** The header line alone (the Test a day and Test a setup tabs: their own reads, plus this small one). */
export function HeaderOnly() {
  const q = useBacktestView('run');
  return <RunHeader view={q.data} error={q.error?.message} />;
}
