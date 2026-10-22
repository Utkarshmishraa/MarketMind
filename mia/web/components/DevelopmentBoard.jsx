'use client';
import {useMemo, useState} from 'react';
import styles from './DevelopmentBoard.module.css';
import {BOARD_LABELS, BOARD_STAGES, mapDevelopmentBoard} from './development/board-model';
import {useDevelopmentBoard} from '@/hooks/useDevelopmentBoard';
import {Card, EmptyState, ErrorState, Loading, PageGrid, PageHeader, StatusChip, IconButton} from './ui';

function savedTime(value) {
  const date = value ? new Date(value) : null;
  return date && Number.isFinite(date.getTime()) ? `${new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short'}).format(date)} IST` : 'Unavailable';
}

// T-467 (T-403 MF6): the repository, branch and freeze window named in the copied handoff (CLAUDE.md, deploy/ops.conf).
export const HANDOFF_WHERE = 'Work in C:\\DONOTDELETE\\MarketMind on branch product-review-2026-10 (pushed to develop and main).';
export const HANDOFF_FREEZE = '08:15-15:45';
export const ARCHITECTURE = [
  ['Overview', '00-overview.webp'], ['1 System', '01-system-architecture.png'], ['2 Cache & data flow', '02-redis-cache-and-data-flow.png'],
  ['3 Desk vs Trades', '03-desk-vs-personal-trades.png'], ['4 Cloud vs laptop', '04-cloud-vs-laptop-deployment.png'],
  ['5 Strategy approval', '05-strategy-research-and-approval.png'],
];
export const ARCHITECTURE_DETAIL = [
  ['Platform detail', '10-detail-platform-data-research-aiad.png'], ['MIA detail', '11-detail-mia-trading-intelligence.png'],
  ['Cache detail', '12-detail-redis-hit-miss-invalidation.png'], ['Desk/Trades detail', '13-detail-desk-vs-trades-workflows.png'],
  ['Deployment detail', '14-detail-deployment-cloud-laptop.png'], ['Research detail', '15-detail-quant-research-pipeline.png'],
];

export default function DevelopmentBoard() {
  const {data, error, loading, refreshing, at, reload} = useDevelopmentBoard();
  const [owner, setOwner] = useState('All');
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('Tasks');
  const [selected, setSelected] = useState(null);
  const [copied, setCopied] = useState(false);
  const view = useMemo(() => mapDevelopmentBoard(data, {owner, category, query}), [data, owner, category, query]);
  const selectedRow = data?.items?.find(row => row.id === selected);

  async function copyHandoff() {
    if (!selectedRow) return;
    const row = selectedRow;
    try {
      await navigator.clipboard.writeText(`Task ${row.id}: ${row.title}\nOwner: ${row.owner}; reviewer: ${row.reviewer}.\nScope/acceptance: ${row.scope}\nCurrent status: ${row.reported_status}`);
      setCopied(true);
    } catch { setCopied(false); }
  }

  return <main className={styles.page} data-development-board>
    <PageHeader title="Development board" purpose="Progress of the build tasks (read-only). Open items are listed first."
      meta={data ? `${data.done_count}/${data.task_count} tasks/reviews reported done · read-only tracker` : error ? 'Unavailable' : 'Loading…'}
      actions={<IconButton icon="refresh" label={refreshing ? 'Refreshing…' : 'Refresh board'} busy={refreshing} onClick={reload} />} />
    {error && <ErrorState title="Development board unavailable" message={`${error}${data ? ' Showing the last fetched snapshot; current stages may have changed.' : ''}`} />}
    <div className={styles.toolbar}>
      <label>Owner <select value={owner} onChange={event => setOwner(event.target.value)}>{['All', 'Codex', 'Claude', 'User'].map(item => <option key={item}>{item}</option>)}</select></label>
      <label>Show <select value={category} onChange={event => setCategory(event.target.value)}>{['Tasks', 'Findings', 'Requirements', 'All'].map(item => <option key={item}>{item}</option>)}</select></label>
      <input aria-label="Search tasks" placeholder="Search task, blocker or requirement" value={query} onChange={event => setQuery(event.target.value)} />
    </div>
    <nav className={styles.architecture} aria-label="Target architecture" data-testid="dev-architecture"><b title="Owner 21 Oct 2026: cross-check every ticket and review against these">Target architecture</b>
      {ARCHITECTURE.map(([label, file]) => <a key={file} href={`/architecture/${file}`} target="_blank" rel="noopener noreferrer">{label}</a>)}
      <details><summary>Detail views</summary>{ARCHITECTURE_DETAIL.map(([label, file]) => <a key={file} href={`/architecture/${file}`} target="_blank" rel="noopener noreferrer">{label}</a>)}</details>
    </nav>
    <div className={styles.filterSummary}><span>{data ? `${view.matchingCount} matching ${category === 'Tasks' ? 'tasks/reviews' : 'items'} · newest 10 shown per stage` : error ? 'No snapshot available' : 'Reading tracker…'}</span><span>Superseded and dropped items are hidden</span></div>
    {loading && !data ? <Loading label="Loading development board" lines={5} /> : data ? <PageGrid column="md" label="Development board stages">
      {BOARD_STAGES.map(stage => {
        const column = view.columns[stage];
        return <Card key={stage} title={<span className={styles.laneTitle}>{BOARD_LABELS[stage]} <span>{column.count}</span></span>}>
          <section className={styles.lane} data-stage={stage} aria-label={BOARD_LABELS[stage]}>
            {column.items.map(row => <button type="button" key={row.id} className={styles.ticket} onClick={() => {setSelected(row.id); setCopied(false);}}>
              <span className={styles.ticketMeta}>{row.id} · {row.priority}</span><strong>{row.title}</strong><small>{row.owner}</small><span className={styles.ticketStatus}>{row.reported_status}</span>
            </button>)}
            {column.count > column.items.length && <p className={styles.moreCount}>Showing newest {column.items.length} of {column.count}</p>}
            {!column.count && <EmptyState title={`No ${BOARD_LABELS[stage].toLowerCase()} items`} />}
          </section>
        </Card>;
      })}
    </PageGrid> : <EmptyState title="No tracker snapshot loaded" action={<button type="button" onClick={() => void reload()}>Refresh to retry</button>} />}
    <footer className={styles.footer}><span>Source: {data?.source || 'Development board'} · Saved {savedTime(data?.updated_at)}</span>
      <StatusChip state={error && data ? 'STALE' : data ? 'LIVE' : 'UNAVAILABLE'} detail={error && data ? 'retained snapshot' : at ? `updated ${savedTime(at)}` : error ? error : 'waiting for first response'} />
    </footer>
    {selectedRow && <div className={styles.backdrop} onClick={() => setSelected(null)}><section className={styles.dialog} role="dialog" aria-modal="true" aria-labelledby="task-title" onClick={event => event.stopPropagation()} onKeyDown={event => {if (event.key === 'Escape') setSelected(null);}}>
      <header className={styles.dialogHeader}><h2 id="task-title">{selectedRow.id}</h2><button autoFocus onClick={() => setSelected(null)} aria-label="Close task details" title="Close">×</button></header>
      <h3>{selectedRow.title}</h3><dl><dt>Owner</dt><dd>{selectedRow.owner}</dd><dt>Reviewer</dt><dd>{selectedRow.reviewer}</dd><dt>Status / blocker</dt><dd>{selectedRow.reported_status}</dd><dt>Files, acceptance and dependencies</dt><dd>{selectedRow.scope || 'See linked tracker section; scope must be claimed before implementation.'}</dd><dt>Section</dt><dd>{selectedRow.section}</dd></dl>
      <button onClick={copyHandoff}>{copied ? 'Copied' : 'Copy agent handoff'}</button>
    </section></div>}
  </main>;
}
