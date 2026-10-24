// T-883: part B of the desk v2 browser test (the cases are in desk-v2-cases.cjs; the parts run in parallel in the
// release gate, each with its own fixture server and browser). Run (WSL): node tests/e2e/desk-v2-b-ui.cjs. Exit 0 = passed.
const CASES = ['T-863', '1920x1080', '390x844', 'T-937', 'T-1648', 'T-966', 'strip 15:25 LIVE', 'strip 16:30 CLOSED'];
require('./desk-v2-cases.cjs').run('desk-v2-b-ui', CASES).catch(e => { console.error(e); process.exit(1); });
