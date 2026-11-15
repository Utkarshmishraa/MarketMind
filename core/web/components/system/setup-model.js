// T-3409: System › Settings's KPI strip, at most six tiles (tests/fact-homes.test.ts "clear at a glance"): the lane's
// verdict, its alerts and not-alerted counts and NIFTY's regime (strategies-model.js strategyKpis), then the backups and
// the Docker data disk (storage-model.js storageKpis). The lane's subscription share is its Collector and coverage
// card's; the backup drive and the total stored are the Backups and disks card's and each store card's. Pure.
export const SETUP_KPIS = Object.freeze(['verdict', 'alerts', 'refused', 'regime', 'backups', 'docker']);

/** The Setup tiles, in SETUP_KPIS order, from the two models' tiles. */
export function setupKpis(laneKpis = [], storageKpis = []) {
  const byId = new Map([...laneKpis, ...storageKpis].map(k => [k.id, k]));
  return SETUP_KPIS.map(id => byId.get(id)).filter(Boolean);
}
