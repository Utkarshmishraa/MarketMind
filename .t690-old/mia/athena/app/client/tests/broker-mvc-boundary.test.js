import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..');
const ROUTES = join(ROOT, 'app', 'api', 'broker');

function routeFiles(directory) {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) return routeFiles(path);
    return name === 'route.js' ? [path] : [];
  });
}

describe('broker API MVC boundary', () => {
  it('keeps every broker route as a transport adapter to the feature controller', () => {
    const routes = routeFiles(ROUTES);
    expect(routes.length).toBeGreaterThanOrEqual(9);

    const violations = routes.flatMap((path) => {
      const source = readFileSync(path, 'utf8');
      const issues = [];
      if (!source.includes("from '@/lib/server/broker/broker-controller.js'")) issues.push('missing controller');
      if (/\bfetch\s*\(/.test(source)) issues.push('performs upstream I/O');
      if (/\b(?:NextResponse|Response)\.json\s*\(/.test(source)) issues.push('maps HTTP responses');
      return issues.length ? [`${path}: ${issues.join(', ')}`] : [];
    });

    expect(violations).toEqual([]);
  });
});
