import { rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

/** Delete this run's data folder (seeded NovaCart and the uploads). */
export default async function globalTeardown(): Promise<void> {
  const dir = process.env.STATLENS_E2E_DATA_DIR;
  // Only ever remove a folder named the way playwright.config.ts names it.
  if (!dir || path.dirname(dir) !== path.normalize(os.tmpdir())) return;
  if (!path.basename(dir).startsWith('statlens-e2e-')) return;
  // The API is still running here; a leftover temp folder must not fail a run.
  await rm(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }).catch(
    (error: unknown) => console.warn(`Could not remove ${dir}: ${String(error)}`),
  );
}
