const {execFileSync} = require('node:child_process');
const ARCHIVED_BUILD_SHA = require('./build-info.json').sha;

const CALVER = /^\d{4}\.\d{2}\.\d{2}-\d+$/;
const SHA = /^[0-9a-f]{7,40}$/i;

function marketMindVersion(env = process.env, runGit = (args) => execFileSync('git', args, {cwd: __dirname, encoding: 'utf8'}).trim(), archivedSha = ARCHIVED_BUILD_SHA) {
  const configured = String(env.NEXT_PUBLIC_MARKETMIND_VERSION || '').trim();
  const placeholder = ['dev', 'development'].includes(configured.toLowerCase());
  if (configured && !(env.NODE_ENV === 'production' && placeholder)) return configured;

  try {
    const tag = runGit(['describe', '--exact-match', '--tags', 'HEAD']);
    if (CALVER.test(tag)) return tag;
  } catch { /* untagged build */ }

  if (env.NODE_ENV === 'production') {
    let sha = env.MARKETMIND_BUILD_SHA || env.GITHUB_SHA || env.SOURCE_VERSION || (SHA.test(archivedSha) ? archivedSha : '');
    if (!sha) {
      try { sha = runGit(['rev-parse', '--short=8', 'HEAD']); } catch { /* exported source without Git metadata */ }
    }
    if (SHA.test(sha)) return sha.slice(0, 8).toLowerCase();
    return 'unversioned';
  }
  return 'dev';
}

module.exports = {marketMindVersion};
