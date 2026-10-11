const OPTIONAL_WATCH_PATHS = new Set([
  '/api/orchestrator/watch/catalogue',
  '/api/orchestrator/watch/chart',
]);

function isExpectedOptional503Failure(failure) {
  const match = /^503 ([A-Z]+) (https?:\/\/\S+)/.exec(failure);
  if (!match || match[1] !== 'GET') return false;

  let url;
  try { url = new URL(match[2]); } catch { return false; }
  return url.protocol === 'http:' && url.hostname === '127.0.0.1' && OPTIONAL_WATCH_PATHS.has(url.pathname);
}

module.exports = {isExpectedOptional503Failure};
