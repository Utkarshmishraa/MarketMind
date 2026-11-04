// Every test starts with a fresh data hub (lib/data-hub.js keeps answers in memory per tab; a test must never read the
// answer an earlier test's mock gave).
import {afterEach} from 'vitest';
import {resetDataHub} from '../lib/data-hub';
import {resetReadOrder} from '../lib/api-client';

// T-2795: and a fresh read order (a test's never-answered read must not hold a later test's connection slot)
afterEach(() => { resetDataHub(); resetReadOrder(); });
