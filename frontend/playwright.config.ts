import os from 'node:os';
import path from 'node:path';
import { defineConfig, devices } from '@playwright/test';

// The suite runs the real app: it seeds NovaCart into a folder of its own, so uploads never
// land in backend/data/. Workers load this file again and inherit the variable; any other
// inherited value (an empty one would mean backend/data/) is replaced.
const dataDirPrefix = path.join(os.tmpdir(), 'statlens-e2e-');
if (!process.env.STATLENS_E2E_DATA_DIR?.startsWith(dataDirPrefix)) {
  process.env.STATLENS_E2E_DATA_DIR = `${dataDirPrefix}${process.pid}-${Date.now()}`;
}

const isCI = Boolean(process.env.CI);

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  // One API process serves every test; running them in turn keeps timings predictable.
  workers: 1,
  forbidOnly: isCI,
  retries: isCI ? 1 : 0,
  timeout: 60_000,
  // Fail inside the CI job's own time limit, so that the report still gets uploaded.
  globalTimeout: isCI ? 10 * 60_000 : 0,
  // The blindspot audit and the model fits take seconds on a cold server.
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  globalTeardown: './e2e/global-teardown.ts',
  use: {
    baseURL: 'http://localhost:5173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
    },
  ],
  // Never reuse a running server: a developer's own API would write uploads into backend/data/.
  webServer: [
    {
      name: 'api',
      command:
        'uv run python -m app.db.seed_novacart && uv run python -m uvicorn app.main:app --port 8000',
      cwd: '../backend',
      env: { STATLENS_DATA_DIR: process.env.STATLENS_E2E_DATA_DIR },
      url: 'http://localhost:8000/api/health',
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      name: 'ui',
      command: 'npm run dev -- --port 5173 --strictPort',
      // Same-origin requests through the Vite proxy, whatever a local .env file says.
      env: { VITE_USE_MOCKS: '0', VITE_API_BASE_URL: '' },
      url: 'http://localhost:5173',
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
