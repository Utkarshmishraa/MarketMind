// T-1641: MIA's real session schedule as the server loader hands it to the client: config/session_schedule.yaml with
// the server reader's day answers (config/session_days.json, written by mia/market_schedule.py) attached.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {parseYamlSubset} from '../../components/dashboard/schedule.js';
import {parseSessionDays} from '../../components/dashboard/server-config.js';

export function realSchedule(configDir) {
  const schedule = parseYamlSubset(readFileSync(path.join(configDir, 'session_schedule.yaml'), 'utf8'));
  schedule.session_days = parseSessionDays(readFileSync(path.join(configDir, 'session_days.json'), 'utf8'));
  return schedule;
}
