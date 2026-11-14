// T-3353 (owner 12 Nov 2026: "E: drive must hold a backup at all times"): the external backup drive not attached is one
// alert in the ONE alert box: plain words (which drive, since when), watch urgency (one soft sound, no banner), no Desk
// link and no Restart. Old code: the shell had no BACKUP_DRIVE_MISSING event, so a `drive` row was never listed.
// SIMULATED payload, fixed clock; behaviour only.
import {describe, expect, it} from 'vitest';
import {evaluate} from '../components/alerts-global/model';
import {alertBox} from '../components/alerts-global/alert-box';

const NOW = Date.parse('2026-11-14T17:00:00Z');   // 22:30 IST
const TITLE = 'Backup drive E: is not attached since 22:20: no backup copy can reach it until you plug it in';
const row = {event_id: 'drv-1', alert_key: 'A-DRV', event_type: 'BACKUP_DRIVE_MISSING', tier: 'action', category: 'DATA',
  event_at: '2026-11-14T16:50:00Z', title: TITLE,
  drive: {drive: 'E:', target: 'E:\\MarketMind-Backups', missing_since: '2026-11-14T16:50:00Z',
    what: 'Every backup copy to the external drive waits until it is attached again.'}};
const monitor = {view: 'alerts', alerts: [row], active: [], alerts_derived: [], queue: {items: []}};

describe('T-3353 the backup drive missing is one alert', () => {
  it('is planned with a soft sound and no banner, never the siren', () => {
    const e = evaluate({monitor, now: NOW}).effects.find((x) => x.event === 'BACKUP_DRIVE_MISSING');
    expect(e).toMatchObject({id: 'A-DRV', severity: 'warn'});
    expect(e.sound).not.toBe('siren');
  });
  it('is listed in the alert box in plain words, with no Desk link, no trade and no Restart', () => {
    const box = alertBox({monitor, now: NOW});
    const item = box.items.find((i) => i.id === 'A-DRV');
    expect(item).toMatchObject({word: 'BACKUP', contract: 'Backup drive', desk: false, tier: 'act'});
    expect(item.line).toContain('E: is not attached');
    expect(item.what).toContain('waits until it is attached again');
    expect(item.service).toBeUndefined();
    expect(item.trade).toBeUndefined();
    expect(box.needYou).toBe(1);
  });
});
