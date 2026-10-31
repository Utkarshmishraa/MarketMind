import {describe, expect, it} from 'vitest';
import {closedBySameClick} from '../components/ui/Popover';

describe('T-2088 drawer toggle suppression belongs to one native event', () => {
  const target = {}; // The same retained opener node across gestures and Desk case updates.
  const closingClick = new Event('click');
  const closed = {id: 'card:events', target, event: closingClick};

  it('suppresses reopening during the very click that toggled the drawer closed', () => {
    expect(closedBySameClick(closed, {target, event: closingClick}, 'card:events')).toBe(true);
  });

  it.each(['click', 'keydown'])('allows a later %s on the same retained opener', type => {
    const later = {target, event: new Event(type)};
    expect(closedBySameClick(closed, later, 'card:events')).toBe(false);
  });

  it('allows the same retained Events opener after a Desk case changes', () => {
    const selectedCaseClick = {target: {}, event: new Event('click')};
    expect(closedBySameClick(closed, selectedCaseClick, 'card:events')).toBe(false);
    const nextCaseEventsClick = {target, event: new Event('click')};
    expect(closedBySameClick(closed, nextCaseEventsClick, 'card:events')).toBe(false);
  });

  it('does not suppress another drawer, another target, or a click without an outside close', () => {
    expect(closedBySameClick(closed, {target, event: closingClick}, 'card:idea')).toBe(false);
    expect(closedBySameClick(closed, {target: {}, event: closingClick}, 'card:events')).toBe(false);
    expect(closedBySameClick(null, {target, event: closingClick}, 'card:events')).toBe(false);
  });
});
