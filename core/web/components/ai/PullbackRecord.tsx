'use client';
// T-3800 (owner 17 Nov 2026: the "Pullback read record" read as run-together text: "AI right44 % (82 of 187)",
// "VerdictVerdict record: ..."): the record as a card of figures. The level first in one line ("Not useful yet", grey, while the AI
// read is worse than always saying "fails"; T-4295), then one table: each read (the AI, each verdict source) with its share right and
// the always-"fails" share on the same reads beside it, the counts as secondary text and the comparison in a word; the
// hallucinations as a labelled figure; the prompt versions as a small table. Every count is the AI service's
// (./ai-screens pullbackRecord); presentation only, nothing here approves or places a trade.
import {Chip, DataTable, FactRows, type Column} from '@/components/ui';
import type {PromptFigure, PullbackRecordSpec, RecordFigure} from './ai-screens';

const LEVEL_WORD = {act: 'Act now', watch: 'Watch', info: 'Info'} as const;
const VERSUS = {worse: ['Worse', 'act'], same: ['Same', 'mute'], better: ['Better', 'ok']} as const;

const share = (pct: number | null, k: number, n: number) => (
  <span><b>{pct === null ? '—' : `${pct} %`}</b> <small>{k} of {n}</small></span>);

const LINE_COLUMNS: Column<RecordFigure>[] = [
  {key: 'label', header: 'Read', render: (r) => <b>{r.label}</b>},
  {key: 'right', header: 'Right', align: 'end', render: (r) => share(r.pct, r.right, r.n)},
  {key: 'fails', header: 'Always "fails"', align: 'end', render: (r) => share(r.failsPct, r.fails, r.n)},
  {key: 'versus', header: 'Against it', render: (r) => (r.versus ? <Chip tone={VERSUS[r.versus][1]} data-versus={r.versus}>{VERSUS[r.versus][0]}</Chip> : '—')},
];

const PROMPT_COLUMNS: Column<PromptFigure>[] = [
  {key: 'version', header: 'Prompt', render: (v) => <span><b>{v.version}</b>{v.inUse ? <> <Chip tone="info">in use</Chip></> : null}</span>},
  {key: 'right', header: 'Test set right', align: 'end', render: (v) => (v.called ? share(v.right === null ? null : Math.round((100 * v.right) / v.called), v.right ?? 0, v.called) : 'no call made')},
  {key: 'fails', header: 'Always "fails"', align: 'end', render: (v) => (v.called && v.fails !== null ? share(Math.round((100 * v.fails) / v.called), v.fails, v.called) : '—')},
  {key: 'brier', header: 'Brier (base rate)', align: 'end', render: (v) => (v.brier === null ? '—'
    : <span><b>{v.brier.toFixed(3)}</b>{v.brierBase === null ? null : <> <small>({v.brierBase.toFixed(3)})</small></>}</span>)},
  {key: 'flag', header: 'Against base rate', render: (v) => (v.flagged ? <Chip tone="watch" title={v.why || undefined}>Worse</Chip> : v.called ? <Chip tone="mute">Not worse</Chip> : '—')},
];

/** The record card's body. */
export default function PullbackRecord({record}: {record: PullbackRecordSpec}) {
  const h = record.hallucinations;
  return <div data-testid="ai-pullback-record" data-level={record.level}>
    <p className="ui-state" data-testid="ai-pullback-level" title={[record.levelWhy, ...record.sentences].join(' · ')}>
      <Chip tone={record.notUseful ? 'mute' : record.level}>{record.notUseful ? 'Not useful yet' : LEVEL_WORD[record.level]}</Chip> <span>{record.levelWords}</span></p>
    {record.lines.length ? <DataTable columns={LINE_COLUMNS} rows={record.lines} rowKey={(r) => r.label} label="Right against always saying fails, same day" />
      : <p className="ui-state">No scored read yet.</p>}
    <FactRows label="Hallucinations" testId="ai-pullback-hallucinations" rows={[{key: 'hallucinations', label: 'Wrong figure or fact',
      value: h ? `${h.pct === null ? '' : `${h.pct} % · `}${h.count} of ${h.answers} answers` : 'No AI answer yet', tone: h && h.count > 0 ? 'act' : undefined,
      hint: 'AI answers that stated a figure or fact not in the evidence'}]} />
    {record.prompts.length ? <DataTable columns={PROMPT_COLUMNS} rows={record.prompts} rowKey={(v) => v.version} label="Prompt versions on the test set" /> : null}
  </div>;
}

export {PullbackRecord};
