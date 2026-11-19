// T-3885 (owner's paste 17 Nov 2026 12:45: a notice and the tab title named "PERSISTENT26NOV6100CE ... Ready, verified"):
// outside the Ideas rows an alert names its contract as the cards do ("PERSISTENT NOV 6100 CE", the one web naming owner
// lib/personal-trades kiteDisplayName through surfaces.js displayContract), never by its raw Kite code. Fails on the old
// code: the hidden-tab flash and the Chrome notice carried the raw code and the voice said no contract at all.
// SIMULATED alert effects; no browser.
import {describe, expect, it} from 'vitest';
import {criticalTitle, effectContractName} from '../components/alerts-global/surfaces.js';
import {notificationText} from '../components/alerts-global/chrome-notify.js';
import {spokenLine} from '../components/alerts-global/alert-voice.js';

const RAW = 'PERSISTENT26NOV6100CE', NAME = 'PERSISTENT Nov 6100 Call';   // T-4226: the one wording of Trades and Charts, not Kite's capitals and CE

describe('T-3885: an alert names its contract by the display name everywhere outside Ideas', () => {
  it('the hidden-tab flash', () => {
    expect(criticalTitle({label: 'Stop level reached', contract: RAW})).toBe(`(!) Stop level reached · ${NAME}`);   // old: the raw code
    expect(criticalTitle({label: 'Stop level reached', contract: 'NIFTY'})).toBe('(!) Stop level reached · NIFTY');
  });
  it('the Chrome notice and the voice', () => {
    expect(effectContractName({symbol: RAW})).toBe(NAME);
    expect(effectContractName({tradingsymbol: 'NIFTY26N1725200CE'})).toBe('NIFTY 17 Nov 25200 Call');
    expect(effectContractName({symbol: 'NIFTY'})).toBe('');
    const ready = {id: 'r', event: 'READY_VERIFIED', everyEvent: true, verified: true, severity: 'good', symbol: RAW};
    expect(notificationText(ready).title).toBe(`New idea ready · ${NAME}`);   // old: 'Ready, verified - PERSISTENT26NOV6100CE'
    expect(spokenLine(ready)).toBe('New idea ready. PERSISTENT 6100 call.');   // old: 'New idea ready.'
    expect(notificationText({event: 'SERVICE_DOWN', service: {service: 'trades', label: 'Trades'}}).title).toBe('Service down. Trades');
  });
});
