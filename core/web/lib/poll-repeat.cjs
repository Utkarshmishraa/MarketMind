// T-1928 / T-2008: the ONE "a poll repeating is not loading" rule of page timing, shared by the in-app beacon
// (lib/page-timing.ts) and the smoke / perf probe (scripts/page-timing.cjs). A read of a path this view already had
// answered is that path's poll repeating (the open positions' live prices every 1 s start inside the quiet gap of the
// last answer, so the view "loaded" until a timer slipped: live 29 Oct, Trades 10-20 s in the probe while every read
// took < 0.6 s), not the page loading. Only the first answer of each path counts, plus any read of it started before
// that answer came (a duplicate read still loads). Paths only: the query string is not part of a path.
// CommonJS so the Node scripts can require it (as lib/stream-paths.cjs).

/** The reads ({path, start, end}) that are loading: each path's reads started at or before its first answer. */
function loadingReads(reads) {
  const answered = new Map();   // path -> end of its first answer
  for (const r of reads) answered.set(r.path, Math.min(answered.get(r.path) ?? Infinity, r.end));
  return reads.filter(r => r.start <= answered.get(r.path));
}

/** The same rule while requests happen (the probe): answered(path) when a read of it ends; isRepeat(path) for a read
 *  that starts after that. */
function pollRepeats() {
  const seen = new Set();
  return {answered: path => { seen.add(path); }, isRepeat: path => seen.has(path)};
}

module.exports = {loadingReads, pollRepeats};
