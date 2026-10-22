export const BOARD_STAGES = ['TODO', 'IN PROGRESS', 'IN REVIEW', 'DONE TODAY', 'BLOCKED'];

export const BOARD_LABELS = {
  TODO: 'To do',
  'IN PROGRESS': 'In progress',
  'IN REVIEW': 'In review',
  'DONE TODAY': 'Done today',
  BLOCKED: 'Blocked',
};

const STATE_MAP = {
  TODO: 'TODO', 'TO DO': 'TODO', OPEN: 'TODO', NEW: 'TODO',
  'IN PROGRESS': 'IN PROGRESS', ACTIVE: 'IN PROGRESS',
  'IN REVIEW': 'IN REVIEW', REVIEW: 'IN REVIEW', 'READY TO DEPLOY': 'IN REVIEW',
  DONE: 'DONE TODAY', COMPLETE: 'DONE TODAY', COMPLETED: 'DONE TODAY', 'DONE TODAY': 'DONE TODAY',
  BLOCKED: 'BLOCKED', 'WAITING ON': 'BLOCKED',
};

function stateOf(row) {
  const raw = String(row?.state || row?.reported_status || '').trim().toUpperCase();
  if (STATE_MAP[raw]) return STATE_MAP[raw];
  if (/BLOCKED|WAITING|NEEDS .* FROM/.test(raw)) return 'BLOCKED';
  if (/IN REVIEW|REVIEW|READY TO DEPLOY/.test(raw)) return 'IN REVIEW';
  if (/DONE|COMPLETE|CLOSED/.test(raw)) return 'DONE TODAY';
  if (/IN PROGRESS|ACTIVE/.test(raw)) return 'IN PROGRESS';
  return 'TODO';
}

function isRetired(row) {
  const text = `${row?.state || ''} ${row?.reported_status || ''} ${row?.title || ''}`.toUpperCase();
  return /\b(SUPERSEDED|DROPPED)\b/.test(text);
}

function ticketNumber(row) {
  const match = String(row?.id || '').match(/(?:T-)?(\d+)/i);
  return match ? Number(match[1]) : 0;
}

export function mapDevelopmentBoard(data, {query = '', today, owner = 'All', category = 'Tasks'} = {}) {
  const normalizedQuery = query.trim().toLowerCase();
  const visible = (data?.items || []).filter(row => {
    const rowCategory = String(row.category || '').toUpperCase();
    const categoryMatch = category === 'All' || category === 'Tasks' && ['TASK', 'REVIEW'].includes(rowCategory)
      || category === 'Findings' && rowCategory === 'FINDING' || category === 'Requirements' && rowCategory === 'REQUIREMENT';
    const ownerMatch = owner === 'All' || String(row.owner || '').includes(owner);
    const textMatch = !normalizedQuery || `${row.id} ${row.title} ${row.scope} ${row.reported_status} ${row.owner}`.toLowerCase().includes(normalizedQuery);
    return !isRetired(row) && categoryMatch && ownerMatch && textMatch;
  });
  const columns = Object.fromEntries(BOARD_STAGES.map(stage => {
    const items = visible.filter(row => stateOf(row) === stage)
      .sort((a, b) => ticketNumber(b) - ticketNumber(a));
    return [stage, {count: items.length, items: items.slice(0, 10)}];
  }));
  return {columns, matchingCount: visible.length, updatedAt: data?.updated_at || null, today: today || null};
}
