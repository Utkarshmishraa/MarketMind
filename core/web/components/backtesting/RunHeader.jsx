'use client';
// The nightly backtest and research run in one line at the top of Research › Strategies, with any part the server
// could not read and its reason.
import {Chip} from '@/components/ui';
import {partNotes, runLine} from './view-model';
import own from './BacktestScreens.module.css';

/** The run in one line and the parts that could not be read. */
export function RunHeader({view, error}) {
  const line = error ? {word: 'Check', tone: 'act', text: `Could not be read: ${error}`, title: ''} : runLine(view?.run);
  const notes = partNotes(view?.parts);
  return <div className={own.runBar} data-testid="backtest-run">
    <span className={own.runWord}><Chip tone={line.tone}>{line.word}</Chip></span>
    <span className={own.runText} title={line.title || undefined} data-testid="backtest-run-line">{line.text}</span>
    {notes.map(p => <span key={p.key} className={own.unread} data-testid="backtest-unreadable" data-state={p.state} title={p.reason || undefined}>{p.label}: {p.text}</span>)}
  </div>;
}
