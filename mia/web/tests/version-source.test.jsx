import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {marketMindVersion} = require('../lib/version-source.cjs');

// T-1810: read at run time from the web container's environment (no build-time inlining, no archived build-info.json)
describe('T-630 shell version source', () => {
  it('uses the promoted CalVer supplied by the release tooling', () => {
    expect(marketMindVersion({NODE_ENV: 'production', MARKETMIND_VERSION: '2026.10.09-3'})).toBe('2026.10.09-3');
  });

  it('uses an exact CalVer Git tag when the release environment is unset', () => {
    const runGit = () => '2026.10.09-2';
    expect(marketMindVersion({NODE_ENV: 'production'}, runGit)).toBe('2026.10.09-2');
  });

  it('uses the container build SHA when a production server is not on a CalVer tag', () => {
    const runGit = () => { throw new Error('no Git metadata'); };
    expect(marketMindVersion({NODE_ENV: 'production', MARKETMIND_BUILD_SHA: 'ABCDEF1234567890'}, runGit)).toBe('abcdef12');
  });

  it('does not accept the legacy development placeholder in production', () => {
    const runGit = () => { throw new Error('no Git metadata'); };
    expect(marketMindVersion({NODE_ENV: 'production', MARKETMIND_VERSION: 'development', GITHUB_SHA: 'fedcba987654'}, runGit)).toBe('fedcba98');
  });

  it('uses the current Git SHA for an untagged production checkout', () => {
    const runGit = args => args[0] === 'describe' ? (() => { throw new Error('untagged'); })() : '12345678abcd';
    expect(marketMindVersion({NODE_ENV: 'production'}, runGit)).toBe('12345678');
  });

  it('labels local development builds as dev and never calls them development', () => {
    expect(marketMindVersion({NODE_ENV: 'development'})).toBe('dev');
  });

  it('uses a neutral label when a production export has no tag or build SHA', () => {
    const runGit = () => { throw new Error('no Git metadata'); };
    expect(marketMindVersion({NODE_ENV: 'production'}, runGit)).toBe('unversioned');
  });
});
