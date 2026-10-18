// T-883: part C of the desk v2 browser test (the cases are in desk-v2-cases.cjs; the parts run in parallel in the
// release gate, each with its own fixture server and browser). Run (WSL): node tests/e2e/desk-v2-c-ui.cjs. Exit 0 = passed.
const CASES = ['T-546', 'T-611', 'T-603', 'T-612', 'T-652', 'T-527', 'T-531', 'T-883', 'T-525', 'T-602', 'T-585', 'T-826', 'T-856', 'T-934', 'T-976', 'T-911', 'T-1026', 'T-1054', 'T-1059', 'T-1060', 'T-1061'];
require('./desk-v2-cases.cjs').run('desk-v2-c-ui', CASES).catch(e => { console.error(e); process.exit(1); });
