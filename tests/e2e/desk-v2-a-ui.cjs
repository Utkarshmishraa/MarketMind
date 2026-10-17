// T-883: part A of the desk v2 browser test (the cases are in desk-v2-cases.cjs; the parts run in parallel in the
// release gate, each with its own fixture server and browser). Run (WSL): node tests/e2e/desk-v2-a-ui.cjs. Exit 0 = passed.
const CASES = ['switch', 'framed', '1366x768', 'T-586', 'T-833', 'T-590', 'throwaway Orchestrator'];
require('./desk-v2-cases.cjs').run('desk-v2-a-ui', CASES).catch(e => { console.error(e); process.exit(1); });
