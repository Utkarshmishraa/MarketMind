// T-1601 (part B): the Desk's sound ownership (T-3266: desk-view.js and its chart / TEST / cap / phone rules went with the
// old Desk) (alerts-global/coordinator.js + desk-presence.js). Fails on the old
// code: desk-view.js had none of these functions (they were inline in desk-v2.js only), and on /orchestrator the shell
// waited DESK_WAIT_MS for a Desk frame that the React Desk never sends, silent and not a desk tab in the election.
// Every payload below is SIMULATED.
import {describe, expect, it} from 'vitest';
import fx from '../components/alerts-global/fx';
import {createShellSound} from '../components/alerts-global/coordinator.js';
import {deskInPage, markDeskInPage, onDeskInPage} from '../components/alerts-global/desk-presence.js';


const memStore = () => {
  const m = new Map();
  return {get length() { return m.size; }, key: i => [...m.keys()][i] ?? null, getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k)};
};

describe('the React Desk in the page: the shell plays the Desk\'s sounds at once (no frame to wait for)', () => {
  const make = (inPage, storage = memStore()) => {
    let t = 1000;
    const s = createShellSound({storage, id: 'S0', now: () => t, deskInPage: () => inPage.on});
    s.start();
    return {s, step: ms => { t += ms; }};
  };
  it('on /orchestrator: plays and reads alerts immediately while the React Desk is drawn', () => {
    const inPage = {on: true};
    const {s} = make(inPage);
    s.focus(); s.setPath('/orchestrator');
    expect(s.shouldPoll(false)).toBe(true);
    expect(s.shellPlays()).toBe(true);
  });
  it('the React Desk tab is a desk tab in the election: it owns sound before a more recently focused tab', () => {
    const storage = memStore();
    let t = 1000;
    const a = createShellSound({storage, id: 'A', now: () => t, deskInPage: () => true});
    const b = createShellSound({storage, id: 'B', now: () => t});
    a.start(); b.start(); a.setPath('/orchestrator'); b.setPath('/dashboard');
    t += 1000; a.focus(); t += 1000; b.focus();
    [a, b].forEach(x => x.onStorage({key: fx.OWNER_PREFIX}));
    expect([a.shellPlays(), b.shellPlays()]).toEqual([true, false]);
  });
  it('desk-presence counts mounts and tells its listeners', () => {
    const seen = [];
    const off = onDeskInPage(on => seen.push(on));
    const r1 = markDeskInPage(), r2 = markDeskInPage();
    expect(deskInPage()).toBe(true);
    r1(); r1();
    expect(deskInPage()).toBe(true);
    r2();
    expect(deskInPage()).toBe(false);
    off();
    expect(seen).toEqual([true, true, true, false]);
  });
});
