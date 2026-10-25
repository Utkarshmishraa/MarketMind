// T-630 / T-1810: the version this web server shows (the ? menu, the post-deploy smoke), read at RUN time by
// app/api/shell/machine. T-1810: it was inlined at build time (next.config.js NEXT_PUBLIC_MARKETMIND_VERSION, plus a
// git-archive substituted lib/build-info.json), so every commit changed the web image and every deploy rebuilt it; the
// stamp is now the container's own MARKETMIND_BUILD_SHA (deploy/docker/compose.yaml web environment), like every service.
const {execFileSync} = require('node:child_process');

const CALVER = /^\d{4}\.\d{2}\.\d{2}-\d+$/;
const SHA = /^[0-9a-f]{7,40}$/i;

function marketMindVersion(env = process.env, runGit = (args) => execFileSync('git', args, {cwd: __dirname, encoding: 'utf8'}).trim()) {
  const configured = String(env.MARKETMIND_VERSION || '').trim();
  const placeholder = ['dev', 'development'].includes(configured.toLowerCase());
  if (configured && !(env.NODE_ENV === 'production' && placeholder)) return configured;

  try {
    const tag = runGit(['describe', '--exact-match', '--tags', 'HEAD']);
    if (CALVER.test(tag)) return tag;
  } catch { /* untagged build */ }

  if (env.NODE_ENV === 'production') {
    let sha = env.MARKETMIND_BUILD_SHA || env.GITHUB_SHA || env.SOURCE_VERSION || '';
    if (!sha) {
      try { sha = runGit(['rev-parse', '--short=8', 'HEAD']); } catch { /* exported source without Git metadata */ }
    }
    if (SHA.test(sha)) return sha.slice(0, 8).toLowerCase();
    return 'unversioned';
  }
  return 'dev';
}

module.exports = {marketMindVersion};
