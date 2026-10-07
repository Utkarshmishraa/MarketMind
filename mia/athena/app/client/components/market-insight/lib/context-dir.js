import { existsSync } from 'node:fs';
import path from 'node:path';
import { CONFIG_FILES } from './context-config';

// T-392: where mia/config lives for the Market insight v2 config route. Kept out of route.js because a Next.js
// route file may export only its handlers (a helper export fails `next build`).
export function configDir(cwd = process.cwd(), env = process.env) {
  if (env.MIA_CONFIG_DIR) return path.resolve(env.MIA_CONFIG_DIR);
  // The client runs from mia/athena/app/client; the Python services read mia/config (Path(__file__).parent.parent).
  const candidates = [path.resolve(cwd, '../../../config'), path.resolve(cwd, 'mia/config'), path.resolve(cwd, 'config')];
  return candidates.find(dir => existsSync(path.join(dir, CONFIG_FILES.marketContext))) || candidates[0];
}

