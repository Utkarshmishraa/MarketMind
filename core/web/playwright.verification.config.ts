import {defineConfig} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';

// Verify an already-running build. Never start/restart a concurrent agent's server. T-1575: default = the local copy's URL
// (deploy/docker/environments.json, `scripts/mm.ps1 dev up`); PLAYWRIGHT_BASE_URL points it elsewhere.
const ENVS = JSON.parse(readFileSync(path.join(__dirname, '..', '..', 'deploy', 'docker', 'environments.json'), 'utf8')).environments;
process.env.PLAYWRIGHT_BASE_URL ||= ENVS.dev.url;
export default defineConfig({
  testDir: './tests/e2e',
  testMatch: ['all-pages-verification.spec.ts','market-desk-readability.spec.ts','dashboard-index-selection.spec.ts','dashboard-redesign.spec.ts'],
  workers: 1,
  retries: 0,
  timeout: 45000,
  expect: {timeout: 10000},
  outputDir: './test-results/page-verification',
  reporter: [['list'], ['json', {outputFile: './test-results/page-verification-results.json'}]],
  use: {baseURL: process.env.PLAYWRIGHT_BASE_URL, trace: 'off', screenshot: 'off', video: 'off'},
  projects: [
    {name: 'desktop', use: {viewport: {width: 1440, height: 900}}},
    {name: 'mobile', use: {viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true}},
  ],
});
