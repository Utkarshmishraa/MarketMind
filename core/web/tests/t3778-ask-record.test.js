// T-3778 (slice): Ask about your own RECORD by kind. The panel shows one block per kind (the trades service's record read,
// as the Trades page's record card says it): trades, won and lost, the net after charges, and a win rate only for a kind with
// enough trades (else the read's own "not enough trades yet" note). Old code: a record card had no blocks (isOwn was false
// and its items were not drawn). SIMULATED data; no fetch.
import {describe, expect, it} from 'vitest';
import {isOwn, ownCard, recordBlocks} from '@/components/ask/ask-own';

const NOW = Date.parse('2026-11-19T10:05:00Z');
const RECORD = {subject: 'record', symbol: null, items: {record: {
  available: true, source: 'Trades service: your own closed trades by kind', as_of: '2026-11-19T10:00:00+00:00', min_n: 30,
  accounts: [{trades: 41, rows: [
    {words: 'All your closed trades', trades: 41, wins: 19, losses: 22, net_total: -4210.5, avg_net: -102.7, worst_loss: 3100, enough: true, win_rate: 0.4634},
    {words: 'Index calls bought', trades: 12, wins: 7, losses: 5, net_total: 1830.25, enough: false, note: 'Not enough trades yet to read a rate (12 of 30 trades).'},
  ]}]}}};

describe('Ask about your own record', () => {
  it('a record card is your own data and draws one block per kind', () => {
    expect(isOwn(RECORD)).toBe(true);
    const {blocks} = ownCard(RECORD, NOW);
    expect(blocks.map((b) => b.title)).toEqual(['All your closed trades', 'Index calls bought']);
    const all = Object.fromEntries(blocks[0].lines.map((l) => [l.label, l.value]));
    expect(all['Trades']).toBe('41');
    expect(all['Won / lost']).toBe('19 / 22');
    expect(all['Win rate']).toBe('46%');
    expect(blocks[0].word).toBe('enough trades');
  });
  it('a kind under the minimum shows its note and no rate', () => {
    const calls = Object.fromEntries(recordBlocks(RECORD.items.record, NOW)[1].lines.map((l) => [l.label, l.value]));
    expect(calls['Win rate']).toBe('Not enough trades yet to read a rate (12 of 30 trades).');
    expect(recordBlocks(RECORD.items.record, NOW)[1].word).toBe('too few to read a rate');
  });
  it('two accounts are named in each block title; nothing is drawn for a record that was not read', () => {
    const two = {...RECORD.items.record, accounts: [{account: 'Account A', trades: 3, rows: [{words: 'All your closed trades', trades: 3}]}]};
    expect(recordBlocks(two, NOW)[0].title).toBe('Account A · All your closed trades');
    expect(recordBlocks({available: false, reason: 'not available: x'}, NOW)).toEqual([]);
    expect(ownCard({subject: 'record', items: {record: {available: false}}, not_answered: 'Your record could not be read (x).'}, NOW).notAnswered)
      .toBe('Your record could not be read (x).');
  });
});
