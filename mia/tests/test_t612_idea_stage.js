// T-612.1 (expert review docs/reviews/2026-10/postsession-2026-10-09/T-612-desk-ia.md table 2.1; user decisions 9 Oct
// ~20:05 Q1-Q8): one pure stage per idea from its three records (idea status + events, inbox status, approval link state).
// Table-driven: every state in the table maps as listed; an unapproved ACTIVE idea is never 'active' (Q8, paper); a revived
// LAPSED -> ENTERED link is Active; unknown states map to the nearest earlier stage with sub 'UNKNOWN STATE'. SIMULATED.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const at = hm => `2026-10-13T${hm}:00+05:30`;
const idea = (status, over = {}) => ({idea_id: 'i-1', status, events: [{type: 'NEW_IDEA', at: at('11:25')}], approval: {inbox_status: null, approved: false, link_state: null}, ...over});
const ev = (...list) => list.map(([type, hm]) => ({type, at: at(hm)}));

test('STAGES registry: six desk stages in lifecycle order, each with its column (and lane for the left ones)', () => {
  assert.deepEqual(M.STAGES.map(s => s.id), ['watch', 'trigger', 'approve', 'waiting', 'active', 'ended']);
  assert.deepEqual(M.STAGES.map(s => s.order), [1, 2, 3, 4, 5, 6]);
  // T-846: every stage is on the left (one list); Watch / Trigger jump to the Watching lane / the cards under the list
  assert.deepEqual(M.STAGES.filter(s => s.column !== 'left').map(s => s.id), []);
  for (const s of M.STAGES.filter(x => x.lane)) assert.ok(M.LANES.some(l => l.id === s.lane), `${s.id} has a lane`);
  assert.deepEqual(M.STAGES.filter(s => !s.lane).map(s => s.id), ['watch', 'trigger']);
});

test('T-736 stage names and totals explain the lane without changing paper/watch semantics', () => {
  assert.deepEqual(M.STAGES.map(s => s.label), ['Watch', 'Trigger', 'To approve', 'Waiting', 'Open', 'Ended']);
  assert.deepEqual(M.STAGES.map(s => s.destination), [
    'Watching lane in the list', 'watchlist cards under the list', 'left-hand To approve lane',
    'left-hand Approved · waiting lane', 'left-hand Active lane', 'left-hand Ended today lane',
  ]);
  const desk = {lanes: [
    {id: 'watching', total: 2, rows: [{ideaId: 'paper-1'}, {ideaId: 'paper-2'}]},
    {id: 'approve', total: 4, rows: []}, {id: 'waiting', total: 1, rows: []},
    {id: 'active', total: 3, rows: []}, {id: 'ended', total: 5, rows: []},
  ]};
  const counts = Object.fromEntries(M.stageCounts(desk, [
    {key: 'paper-1', idea_id: 'paper-1', stage: 'WATCHLIST'}, {key: 'trigger-1', idea_id: 'trigger-1', stage: 'PENDING'},
  ], 'all').map(s => [s.id, s.count]));
  assert.deepEqual(counts, {watch: 2, trigger: 1, approve: 4, waiting: 1, active: 3, ended: 5});
  assert.equal(M.tabDef('all').label, 'All types');
});

const CASES = [
  // [what, idea, overrides, stage, label, extra checks]
  ['S1 watch: WATCH', idea('WATCH'), {}, 'watch', 'WATCH'],
  ['S1 watch: WATCH_ONLY', idea('WATCH_ONLY'), {}, 'watch', 'WATCH'],
  ['S1 watch: APPROACHING', idea('APPROACHING'), {}, 'watch', 'APPROACHING'],
  ['S1 watch: WATCHLIST', idea('WATCHLIST'), {}, 'watch', 'WATCH'],
  ['S2 trigger set: staged PENDING (IDEA, not ACTIVATED)', idea('PENDING', {events: ev(['IDEA', '10:05'])}), {}, 'trigger', 'TRIGGER SET'],
  ['S3 approve: inbox PENDING_APPROVAL', idea('ACTIVE', {approval: {inbox_status: 'PENDING_APPROVAL'}}), {}, 'approve', 'TO APPROVE'],
  ['S3 approve: HELD_BACKTEST is shown (not approvable: the row decides)', idea('ACTIVE', {approval: {inbox_status: 'HELD_BACKTEST'}}), {}, 'approve', 'TO APPROVE'],
  ['S4 waiting: link WAITING_ENTRY', idea('ACTIVE', {approval: {inbox_status: 'APPROVED', approved: true, link_state: 'WAITING_ENTRY'}}), {}, 'waiting', 'WAITING'],
  ['S4 waiting: inbox APPROVED, link unknown', idea('ACTIVE'), {inbox: 'APPROVED'}, 'waiting', 'APPROVED', s => assert.equal(s.sub, 'link state UNKNOWN')],
  ['S5 active: link ENTERED', idea('ACTIVE', {approval: {inbox_status: 'APPROVED', approved: true, link_state: 'ENTERED'}}), {}, 'active', 'ACTIVE'],
  ['S5a active with T1 and stop at cost', idea('ACTIVE', {events: ev(['NEW_IDEA', '11:25'], ['TARGET_1_HIT', '13:40'], ['STOP_TO_COST', '13:41']), approval: {approved: true, link_state: 'ENTERED'}}), {}, 'active', 'ACTIVE',
    s => assert.equal(s.sub, 'T1 ✓ · stop at cost')],
  ['revived link: LAPSED then ENTERED (the link now says ENTERED) is Active', idea('ACTIVE', {approval: {inbox_status: 'APPROVED', approved: true, link_state: 'ENTERED'}}), {}, 'active', 'ACTIVE'],
  ['S6 ended win: link CLOSED after T2', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['TARGET_2_HIT', '14:20']), approval: {approved: true, link_state: 'CLOSED'}}), {}, 'ended', 'T2 ✓',
    s => { assert.equal(s.sub, 'win/exit'); assert.equal(s.at, at('14:20')); assert.equal(s.paper, false); }],
  ['S6 ended: TIME_EXIT', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['TIME_EXIT', '15:10']), approval: {approved: true, link_state: 'CLOSED'}}), {}, 'ended', 'TIME EXIT'],
  ['S6 ended: EXPIRY_EXIT', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['EXPIRY_EXIT', '15:10']), approval: {approved: true, link_state: 'CLOSED'}}), {}, 'ended', 'EXPIRY EXIT'],
  ['S6 ended: TRAILING_STOP_HIT', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['TRAILING_STOP_HIT', '14:00']), approval: {approved: true, link_state: 'CLOSED'}}), {}, 'ended', 'TRAIL STOP', s => assert.equal(s.sub, 'stopped')],
  ['S7 ended stopped: STOP_HIT', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['STOP_HIT', '13:05']), approval: {approved: true, link_state: 'CLOSED'}}), {}, 'ended', 'STOPPED', s => assert.equal(s.sub, 'stopped')],
  ['S7 ended stopped: CONVERTED (FLASH_STOP_BREACHED)', idea('CONVERTED', {events: ev(['NEW_IDEA', '11:25'], ['CONVERTED', '12:40']), approval: {approved: true}}), {}, 'ended', 'CONVERTED', s => assert.equal(s.sub, 'stopped')],
  ['S8 did not happen: inbox LAPSED', idea('EXPIRED'), {inbox: 'LAPSED'}, 'ended', 'LAPSED', s => assert.equal(s.sub, 'did not happen')],
  ['S8 did not happen: inbox REJECTED', idea('EXPIRED'), {inbox: 'REJECTED'}, 'ended', 'REJECTED'],
  ['S8 did not happen: link LAPSED', idea('ACTIVE', {approval: {approved: true, link_state: 'LAPSED'}}), {}, 'ended', 'LAPSED'],
  ['S8 did not happen: link SKIPPED', idea('ACTIVE', {approval: {approved: true, link_state: 'SKIPPED'}}), {}, 'ended', 'SKIPPED'],
  ['S8 did not happen: idea EXPIRED (IDEA_EXPIRED)', idea('EXPIRED', {events: ev(['NEW_IDEA', '11:25'], ['IDEA_EXPIRED', '14:30'])}), {}, 'ended', 'EXPIRED', s => assert.equal(s.at, at('14:30'))],
  ['S8 did not happen: CANCELLED', idea('CANCELLED'), {}, 'ended', 'CANCELLED'],
  ['S8 did not happen: UNDERLYING_INVALIDATION', idea('UNDERLYING_INVALIDATION'), {}, 'ended', 'INVALIDATED'],
  ['Q8 paper: not approved, engine still tracking (ACTIVE, no link, no inbox record) is NEVER active', idea('ACTIVE'), {}, 'watch', 'RUNNING (paper)', s => assert.equal(s.paper, true)],
  ['Q8 paper: lapsed while the engine kept tracking', idea('ACTIVE'), {inbox: 'LAPSED'}, 'ended', 'LAPSED', s => { assert.equal(s.paper, true); assert.equal(s.paperText, 'paper: running (not your trade)'); }],
  ['Q8 paper: rejected, then the engine saw T1', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['TARGET_1_HIT', '13:40'])}), {inbox: 'REJECTED'}, 'ended', 'REJECTED',
    s => { assert.equal(s.paper, true); assert.equal(s.paperText, 'paper: T1 ✓ 13:40'); }],
  ['Q8 paper: never approved and closed by its stop', idea('CLOSED', {events: ev(['NEW_IDEA', '11:25'], ['STOP_HIT', '13:05'])}), {}, 'ended', 'STOPPED', s => { assert.equal(s.paper, true); assert.equal(s.paperText, 'paper: STOPPED 13:05'); }],
  ['unknown idea status with no other record: nearest earlier stage, said so', idea('SOMETHING_NEW'), {}, 'watch', 'SOMETHING_NEW', s => assert.equal(s.sub, 'UNKNOWN STATE')],
  ['unknown inbox status: shown in To approve (the row decides approvability), said so', idea('SOMETHING_NEW', {approval: {inbox_status: 'ODD'}}), {}, 'approve', 'ODD', s => assert.equal(s.sub, 'UNKNOWN STATE')],
];
for (const [what, i, o, stage, label, more] of CASES) {
  test(`ideaStage: ${what}`, () => {
    const s = M.ideaStage(i, o);
    assert.equal(s.stage, stage, `${what}: stage`);
    assert.equal(s.label, label, `${what}: label`);
    assert.ok(M.STAGES.some(x => x.id === s.stage), 'a registered stage');
    if (more) more(s);
  });
}

test('Q8 invariant: an idea you did not approve is never active, whatever its status, events or inbox state', () => {
  for (const status of ['ACTIVE', 'CLOSED', 'PENDING', 'WATCH', 'EXPIRED', 'CONVERTED']) {
    for (const inbox of [null, 'LAPSED', 'REJECTED']) {
      assert.notEqual(M.ideaStage(idea(status, {events: ev(['NEW_IDEA', '11:25'], ['TARGET_1_HIT', '13:40'])}), {inbox}).stage, 'active', `${status}/${inbox}`);
    }
  }
});
