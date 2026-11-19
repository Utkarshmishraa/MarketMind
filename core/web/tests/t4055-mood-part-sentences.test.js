// T-4055 (the Ideas page, live 19 Nov 2026, Market mood measures): the service's part reasons are lower-case clauses
// ('option positioning is balanced', 'India VIX 16.11, rising 3.47 % today') and were joined to the next sentence with
// no stop: 'option positioning is balanced As of the close. Not measured yet'. Each reason is a sentence of its own.
// Fails on the old code. SIMULATED mood body.
import {describe, expect, it} from 'vitest';
import {partRows} from '../components/mood/mood-model';

const mood = {record: {parts: {positioning: {text: 'Not measured yet: 5 of the 40 sessions needed.'}}},
  parts: [{key: 'positioning', name: 'Option positioning', reading: 0, status: 'OK', reason: 'option positioning is balanced', read_label: 'as of the close'},
    {key: 'volatility', name: 'Volatility', reading: -1, status: 'OK', reason: 'India VIX 16.11, rising 3.47 % today.', read_label: 'read at 15:00'}]};

describe('T-4055 mood part sentences', () => {
  it('a reason starts with a capital and ends with a stop before the next sentence', () => {
    const rows = partRows(mood);
    expect(rows[0].sentence).toBe('Option positioning is balanced. As of the close. Not measured yet: 5 of the 40 sessions needed.');
    expect(rows[1].sentence).toBe('India VIX 16.11, rising 3.47 % today. Read at 15:00.');   // a reason with its stop gets no second one
  });
  it('a part with no reason says nothing extra', () => {
    expect(partRows({parts: [{key: 'news', name: 'News', reading: null, status: 'UNAVAILABLE'}]})[0].sentence).toBe('');
  });
});
