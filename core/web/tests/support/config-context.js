// T-1208: the Orchestrator's config/context answer as the pages receive it, for the client unit tests:
// tests/fixtures/config-context.json, generated from core's REAL config files (`python -m orchestrator.config_context
// write`, from core/; core/orchestrator/tests/test_t1208_config_context.py fails when it is stale), so a schedule or rule
// change moves these tests with it. The web parses no config file itself.
import {readFileSync} from 'node:fs';

const FIXTURE = new URL('../fixtures/config-context.json', import.meta.url);

/** A fresh copy of the payload (a test may change it). */
export function configContext() {
  return JSON.parse(readFileSync(FIXTURE, 'utf8'));
}
