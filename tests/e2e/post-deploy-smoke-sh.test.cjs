// T-1539: scripts/post-deploy-smoke.sh hands the smoke the live stack's last good run (its result.json) to compare
// failed-request counts with. The real script runs in a copy of the repo with a stand-in for the Playwright part.
// Needs bash and node (WSL): node --test tests/e2e/post-deploy-smoke*.test.cjs
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const ROOT = path.join(__dirname, '..', '..');
const ENVS = JSON.parse(fs.readFileSync(path.join(ROOT, 'deploy', 'docker', 'environments.json'), 'utf8')).environments;

const FAKE_CJS = `const fs = require('fs'), path = require('path');
const a = process.argv, out = a[a.indexOf('--out') + 1];
fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify({argv: a.slice(2)}));
process.exit(Number(process.env.FAKE_SMOKE_EXIT || 0));
`;

function fakeRepo() {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-sh-'));
  fs.mkdirSync(path.join(repo, 'scripts'));
  fs.mkdirSync(path.join(repo, 'deploy', 'docker'), {recursive: true});
  fs.copyFileSync(path.join(ROOT, 'scripts', 'post-deploy-smoke.sh'), path.join(repo, 'scripts', 'post-deploy-smoke.sh'));
  // The smoke script resolves node_modules before invoking the fake runner; keep this fixture hermetic and offline.
  fs.writeFileSync(path.join(repo, 'scripts', 'nm-cache.sh'), 'nm_for() { echo fixture-node-modules; }\n');
  fs.copyFileSync(path.join(ROOT, 'deploy', 'docker', 'environments.json'), path.join(repo, 'deploy', 'docker', 'environments.json'));
  fs.writeFileSync(path.join(repo, 'scripts', 'post-deploy-smoke.cjs'), FAKE_CJS);
  return repo;
}

function smoke(repo, sha, exit, {base = ENVS.prod.url, pages = ''} = {}) {
  const r = spawnSync('bash', [path.join(repo, 'scripts', 'post-deploy-smoke.sh'), sha, base, sha, pages],
    {env: {...process.env, FAKE_SMOKE_EXIT: String(exit)}, encoding: 'utf8'});
  const dir = path.join(repo, 'local-data', 'deploy-smoke');
  const out = fs.readFileSync(path.join(dir, 'latest.txt'), 'utf8').trim();
  const argv = JSON.parse(fs.readFileSync(path.join(out, 'result.json'), 'utf8')).argv;
  const i = argv.indexOf('--baseline');
  const lastGood = path.join(dir, 'last-good-run.txt');
  return {code: r.status, out, baseline: i >= 0 ? argv[i + 1] : null, lastGood: fs.existsSync(lastGood) ? fs.readFileSync(lastGood, 'utf8').trim() : null};
}

test('the live smoke compares with the last PASSED full run of the live stack, never a failed, dev or hotfix run', () => {
  const repo = fakeRepo();
  try {
    const first = smoke(repo, 'aaaa1111bbbb', 0);
    assert.equal(first.code, 0);
    assert.equal(first.baseline, null);                                    // nothing to compare with yet
    assert.equal(first.lastGood, first.out);

    const failed = smoke(repo, 'cccc2222dddd', 1);
    assert.equal(failed.code, 1);
    assert.equal(failed.baseline, path.join(first.out, 'result.json'));     // compared with the good run
    assert.equal(failed.lastGood, first.out);                              // a failed run is not the next baseline

    const dev = smoke(repo, 'eeee3333ffff', 0, {base: ENVS.dev.url});
    assert.equal(dev.baseline, null);                                      // the dev stack is not compared with live
    assert.equal(dev.lastGood, first.out);

    const hotfix = smoke(repo, 'abab4444cdcd', 0, {pages: '/orchestrator'});
    assert.equal(hotfix.baseline, path.join(first.out, 'result.json'));
    assert.equal(hotfix.lastGood, first.out);                              // a few pages are not a full baseline

    const next = smoke(repo, 'fefe5555abab', 0);
    assert.equal(next.baseline, path.join(first.out, 'result.json'));
    assert.equal(next.lastGood, next.out);
  } finally {
    fs.rmSync(repo, {recursive: true, force: true});
  }
});
