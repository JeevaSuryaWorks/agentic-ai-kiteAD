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
function readBoolean(name: string, defaultValue: boolean): boolean {
  const value = process.env[name]?.trim().toLowerCase();
  if (!value) return defaultValue;
  if (value === 'true' || value === '1') return true;
  if (value === 'false' || value === '0') return false;
  throw new Error(`${name} must be true, false, 1, or 0`);
}

function readDelay(name: string, defaultValue: number): number {
  const value = process.env[name]?.trim();
  if (!value) return defaultValue;
  const delay = Number(value);
  if (!Number.isSafeInteger(delay) || delay < 0) {
    throw new Error(`${name} must be a non-negative integer`);
  }
  return delay;
}

function readBaseURL(): string | undefined {
  const value = process.env.BASE_URL?.trim();
  if (!value) return undefined;

  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error('BASE_URL must be an absolute HTTP or HTTPS URL');
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error('BASE_URL must use HTTP or HTTPS');
  }
  return value;
}

const headless = readBoolean('HEADLESS', true);
const slowMo = readDelay('SLOWMO', headless ? 0 : 100);
const artifactsDir = process.env.ARTIFACTS_DIR || path.resolve(__dirname, 'artifacts');
const baseURL = readBaseURL();

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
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
    baseURL,
    viewport: { width: 1280, height: 720 },
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    screenshot: 'off', // we capture our own richer failure artifacts
    video: 'retain-on-failure',
    trace: 'retain-on-failure',
  },
});

export { artifactsDir };
