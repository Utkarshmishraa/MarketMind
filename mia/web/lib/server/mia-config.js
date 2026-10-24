// T-1208 (server only): the ONE place the web server reads MIA's own config files (mia/config). Every server loader
// (Dashboard, Session and checks, Settings, Personal trades, the shell strip, Market insight) gets the file texts from
// readConfigFiles and the values from the three YAML readers below; no other web file names a config file or opens it.
// A file that cannot be read is null, so the page shows UNAVAILABLE instead of a number written in code.
import {existsSync} from 'node:fs';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {yamlScalar} from '@/components/dashboard/schedule';

/** Every mia/config file the web server reads, by the key the loaders use. */
export const CONFIG_FILES = {
  schedule: 'session_schedule.yaml',
  sessionDays: 'session_days.json',   // T-1641: the server schedule reader's day answers (mia/market_schedule.py write)
  calendar: 'market_calendar.json',
  risk: 'risk.yaml',
  ideas: 'ideas.yaml',
  earlyExit: 'early_exit.yaml',
  broker: 'broker_rules.yaml',
  batches: 'batches.yaml',
  marketEvents: 'market_events.yaml',
  marketContext: 'market_context.yaml',
};

/** mia/config: MIA_CONFIG_DIR, else the first of ../config (the app runs from mia/web), mia/config, config that exists. */
export function configDir(cwd = process.cwd(), env = process.env) {
  if (env.MIA_CONFIG_DIR) return path.resolve(env.MIA_CONFIG_DIR);
  const candidates = [path.resolve(cwd, '../config'), path.resolve(cwd, 'mia/config'), path.resolve(cwd, 'config')];
  return candidates.find(dir => existsSync(path.join(dir, CONFIG_FILES.schedule))) || candidates[0];
}

/** A file's text, or null when it cannot be read. */
export async function readText(file, read = readFile) {
  try { return await read(file, 'utf8'); } catch { return null; }
}

/** {key: text | null} for the named CONFIG_FILES keys (all by default), each read once. The holiday calendar honours
 *  MARKET_CALENDAR_FILE, like the Python services. */
export async function readConfigFiles(dir = configDir(), {keys = Object.keys(CONFIG_FILES), read = readFile, env = process.env} = {}) {
  const fileOf = key => (key === 'calendar' && env.MARKET_CALENDAR_FILE ? env.MARKET_CALENDAR_FILE : path.join(dir, CONFIG_FILES[key]));
  const entries = await Promise.all(keys.map(async key => [key, await readText(fileOf(key), read)]));
  return Object.fromEntries(entries);
}

const lines = text => String(text || '').split(/\r?\n/);
const sectionStart = (all, section) => all.findIndex(l => new RegExp(`^${section}:\\s*(#.*)?$`).test(l));

/** A top-level scalar or inline list (`key: value`), or null. */
export function topValue(text, key) {
  for (const line of lines(text)) {
    const m = new RegExp(`^${key}:\\s*([^#]*?)\\s*(#.*)?$`).exec(line);
    if (m) return yamlScalar(m[1]);
  }
  return null;
}

/** A direct child value of a top-level YAML section (`section:` then `  key: value`), or null. */
export function sectionValue(text, section, key) {
  const all = lines(text);
  const start = sectionStart(all, section);
  if (start < 0) return null;
  let childIndent = null;
  for (let i = start + 1; i < all.length; i += 1) {
    const line = all[i];
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const indent = line.length - line.trimStart().length;
    if (indent === 0) break;
    if (childIndent === null) childIndent = indent;
    if (indent !== childIndent) continue;
    const m = new RegExp(`^\\s+${key}:\\s*([^#]*?)\\s*(#.*)?$`).exec(line);
    if (m) return yamlScalar(m[1]);
  }
  return null;
}

/** A scalar under `section -> child -> key`, as text (quotes removed), or null. */
export function nestedValue(text, section, child, key) {
  const all = lines(text);
  const start = sectionStart(all, section);
  if (start < 0) return null;
  let inChild = false, childIndent = null;
  for (let i = start + 1; i < all.length; i += 1) {
    const line = all[i];
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const indent = line.length - line.trimStart().length;
    if (indent === 0) break;
    if (!inChild) {
      const match = new RegExp(`^(\\s+)${child}:\\s*(#.*)?$`).exec(line);
      if (match) { inChild = true; childIndent = match[1].length; }
      continue;
    }
    if (indent <= childIndent) break;
    const match = new RegExp(`^\\s+${key}:\\s*"?([^"#]*?)"?\\s*(#.*)?$`).exec(line);
    if (match) return match[1].trim() || null;
  }
  return null;
}
