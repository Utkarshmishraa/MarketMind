import { loadSessionConfig } from '@/components/session-v2/server-config';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { CONFIG_FILES, buildContextConfig } from '@/components/market-insight/lib/context-config.js';
import { configDir } from '@/components/market-insight/lib/context-dir.js';
import { marketInsightContextDto } from './context-dto.js';

async function readConfigFile(directory, name, read = readFile) {
  try {
    return await read(path.join(directory, name), 'utf8');
  } catch {
    return null;
  }
}

export function createMarketInsightContextService({ directory = configDir, read = readFile, build = buildContextConfig, session = loadSessionConfig } = {}) {
  return {
    async get() {
      const dir = directory();
      const entries = await Promise.all(Object.entries(CONFIG_FILES).map(async ([key, name]) => [key, await readConfigFile(dir, name, read)]));
      const files = Object.fromEntries(entries);
      const config = await session(dir);
      const context = build(files, config?.schedule);
      for (const [key, name] of Object.entries(CONFIG_FILES)) {
        if (files[key] === null) context.problems.push(`${name} not found`);
      }
      return marketInsightContextDto(context);
    },
  };
}

export const marketInsightContextService = createMarketInsightContextService();
