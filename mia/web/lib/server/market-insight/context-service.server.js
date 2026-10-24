import { dashboardConfig } from '@/components/dashboard/server-config';
import { buildContextConfig } from '@/components/market-insight/lib/context-config.js';
import { CONFIG_FILES, configDir, readConfigFiles } from '@/lib/server/mia-config';
import { marketInsightContextDto } from './context-dto.js';

// T-1208: the Insight context reads each file once through the one web config reader; the schedule and holiday
// calendar are the shell loader's derivation (dashboardConfig) of that same read, not a second parser.
const KEYS = ['marketContext', 'risk', 'calendar', 'schedule', 'sessionDays'];
const REQUIRED = ['marketContext', 'risk', 'calendar'];

export function createMarketInsightContextService({ directory = configDir, read, env } = {}) {
  return {
    async get() {
      const files = await readConfigFiles(directory(), { keys: KEYS, read, env });
      const context = buildContextConfig(files, dashboardConfig(files));
      for (const key of REQUIRED) {
        if (files[key] === null) context.problems.push(`${CONFIG_FILES[key]} not found`);
      }
      return marketInsightContextDto(context);
    },
  };
}

export const marketInsightContextService = createMarketInsightContextService();
