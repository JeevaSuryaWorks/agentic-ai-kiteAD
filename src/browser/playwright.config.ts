import { defineConfig } from '@playwright/test';
import path from 'path';

/**
 * Modes:
 * - Headless (default): fast CI/agent runs.
 * - Headed (demo):      HEADLESS=false (or `npm run test:demo`) to watch the browser.
 *
 * Environment variables:
 *   HEADLESS=false        Run with a visible browser window.
 *   SLOWMO=250            Slow actions by N ms (useful in demo mode).
 *   ARTIFACTS_DIR=...     Override artifacts output directory.
 *   BASE_URL=...          Base URL used by tests/replay when steps use relative URLs.
 */
const headless = process.env.HEADLESS
  ? process.env.HEADLESS !== 'false' && process.env.HEADLESS !== '0'
  : true;
const slowMo = process.env.SLOWMO ? Number(process.env.SLOWMO) : headless ? 0 : 100;
const artifactsDir = process.env.ARTIFACTS_DIR || path.resolve(__dirname, 'artifacts');

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1, // deterministic replay / shared diagnostic traces
  reporter: [['list'], ['html', { open: 'never', outputFolder: path.join(artifactsDir, 'html-report') }]],
  outputDir: path.join(artifactsDir, 'test-results'),
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  use: {
    headless,
    launchOptions: {
      slowMo,
    },
    baseURL: process.env.BASE_URL,
    viewport: { width: 1280, height: 720 },
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    screenshot: 'off', // we capture our own richer failure artifacts
    video: 'retain-on-failure',
    trace: 'retain-on-failure',
  },
});

export { artifactsDir };
