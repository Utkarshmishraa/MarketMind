import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {configContext} from './support/config-context.js';
import {CONTEXT_CONFIG} from './market-insight-fixtures.js';

// T-925 / T-1208: one reader per config file. The Orchestrator (core/orchestrator/config_context.py) reads core/config
// and serves GET /api/orchestrator/config-context; the web parses no config file and names none as a file input. The
// only files the web runtime opens are this server's environment (machine role, Kite redirect) and the service token.
const client = path.resolve(__dirname, '..');
function sources(dir) {
  return readdirSync(dir, {withFileTypes: true}).flatMap(entry => {
    if (entry.name.startsWith('.') || ['node_modules', 'tests', 'test-results', 'playwright-report'].includes(entry.name)) return [];
    const file = path.join(dir, entry.name);
    return entry.isDirectory() ? sources(file) : /\.[cm]?[jt]sx?$/.test(entry.name) ? [file] : [];
  });
}
const code = file => readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, '');
const rel = file => path.relative(client, file).replaceAll('\\', '/');
const runtime = () => ['app', 'components', 'lib', 'hooks'].flatMap(dir => sources(path.join(client, dir)));

describe('guard (T-1208): the web reads no core/config file', () => {
  it('no runtime file names a core/config file', () => {
    const names = /["'`][^"'`]*\b(?:session_schedule\.yaml|session_days\.json|market_calendar\.json|risk\.yaml|ideas\.yaml|early_exit\.yaml|broker_rules\.yaml|batches\.yaml|market_events\.yaml|market_context\.yaml)["'`]/;
    // T-1745: \bfs/ - the Desk's /ui-prefs/ URL (lib/desk-logic/desk-model.js) is not a file-system read
    const readers = runtime().filter(file => names.test(code(file)) && /readFile|\bfs\//.test(code(file))).map(rel);
    expect(readers).toEqual([]);
  });

  it('only the environment readers and the service-token reader open files', () => {
    const fsUsers = runtime().filter(file => /from\s+["'](?:node:)?fs(?:\/promises)?["']|require\(\s*["'](?:node:)?fs/.test(code(file))).map(rel);
    expect(fsUsers.sort()).toEqual(['components/settings/server-config.js', 'components/system/server-config.js',
      'lib/server/service-token.server.js']);
  });

  it('no YAML / config parser is defined in the web', () => {
    const copies = sources(client)
      .filter(file => /\bfunction\s+(?:sectionValue|nestedValue|nestedYamlValue|topValue|yamlBlock|yamlScalar|parseYamlSubset|configDir|readConfigFiles|parseCalendar|timerSlots|parseMarketContext|parseOptionQuality)\b/.test(code(file)))
      .map(rel);
    expect(copies).toEqual([]);
  });
});

describe('Insight context contract', () => {
  it('the e2e/unit Insight fixture has the shape of the config/context answer\'s insight block', () => {
    const shape = body => Object.fromEntries(Object.entries(body).map(([k, v]) => [k, v && typeof v === 'object' && !Array.isArray(v) ? Object.keys(v).sort() : typeof v]));
    expect(shape(CONTEXT_CONFIG)).toEqual(shape(configContext().insight));
  });
});
