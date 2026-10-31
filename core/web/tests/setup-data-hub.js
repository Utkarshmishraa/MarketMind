// Every test starts with a fresh data hub (lib/data-hub.js keeps answers in memory per tab; a test must never read the
// answer an earlier test's mock gave).
import {afterEach} from 'vitest';
import {resetDataHub} from '../lib/data-hub';

afterEach(() => { resetDataHub(); });
