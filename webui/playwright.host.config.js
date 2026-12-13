// Playwright against the REAL Python host API (webui/e2e-host + tests/e2e_host/server.py).
// Needs the production build (served by the shim) and the Python requirements.
// Run: npm run test:host   (BELEG_PYTHON picks the interpreter; default .build_venv, else PATH)
// No webServer and no fixed port: every test starts its own shim on a free loopback port.
import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './e2e-host',
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0, // a flaky run against the real backend must be seen, not retried away
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: 'list',
  use: { trace: 'retain-on-failure' },
  projects: [{
    name: 'chromium',
    use: {
      ...devices['Desktop Chrome'],
      launchOptions: process.env.PW_CHROMIUM
        ? { executablePath: process.env.PW_CHROMIUM, args: ['--no-sandbox'] }
        : {},
    },
  }],
})
