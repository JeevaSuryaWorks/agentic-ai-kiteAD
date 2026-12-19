import { createServer } from 'http';
import path from 'path';
import { test, expect } from '@playwright/test';
import { BrowserTools } from '../src/actions';
import { loadReproCase } from '../src/replay/repro';
import { runReproCase } from '../src/replay/runner';

/**
 * Deterministic replay runner.
 *
 * Usage:
 *   npx playwright test tests/repro.spec.ts
 *   REPRO_FILE=./repros/my-bug.json npx playwright test tests/repro.spec.ts
 *   npm run replay -- (uses default example)
 *
 * The repro JSON drives the exact step sequence. On failure the runner captures
 * a screenshot + DOM snapshot + diagnostics summary as test artifacts.
 */
const reproFile = process.env.REPRO_FILE
  ? path.resolve(process.env.REPRO_FILE)
  : path.resolve(__dirname, '../repros/bug-report.example.json');

test.describe('deterministic repro replay', () => {
  test('resolves relative navigation against an HTTP base URL', async ({ page }, testInfo) => {
    const server = createServer((_request, response) => {
      response.writeHead(200, { 'content-type': 'text/html' });
      response.end('<!doctype html><html><body><h1>Live target</h1></body></html>');
    });
    await new Promise<void>((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', resolve);
    });

    try {
      const address = server.address();
      if (!address || typeof address === 'string') throw new Error('Failed to start local HTTP test server');
      const baseURL = `http://127.0.0.1:${address.port}/app/`;
      const tools = new BrowserTools(page, {
        artifactsDir: testInfo.outputDir,
        captureOnFailure: true,
      });
      const result = await runReproCase(
        page,
        {
          name: 'relative live URL',
          baseURL,
          steps: [
            { action: 'navigate', url: 'login' },
            { action: 'assert_visible', target: { role: 'heading', name: 'Live target' } },
          ],
        },
        tools,
      );

      expect(result.ok, result.error).toBe(true);
      expect(page.url()).toBe(`${baseURL}login`);
    } finally {
      await new Promise<void>((resolve, reject) => {
        server.close((error) => (error ? reject(error) : resolve()));
      });
    }
  });

  test('only a failed assertion counts as a reproduced bug', async ({ page }, testInfo) => {
    const tools = new BrowserTools(page, {
      artifactsDir: testInfo.outputDir,
      defaultTimeout: 1000,
      captureOnFailure: true,
    });
    const fixtureUrl = `file:///${path.resolve(__dirname, 'fixtures/login.html').replace(/\\/g, '/')}`;

    const actionFailure = await runReproCase(
      page,
      {
        name: 'missing action target',
        steps: [
          { action: 'navigate', url: fixtureUrl },
          { action: 'click', target: { role: 'button', name: 'Missing button' }, timeout: 100 },
        ],
      },
      tools,
    );
    expect(actionFailure.ok).toBe(false);
    expect(actionFailure.failureKind).toBe('action');

    const assertionFailure = await runReproCase(
      page,
      {
        name: 'incorrect expected content',
        steps: [
          { action: 'navigate', url: fixtureUrl },
          { action: 'assert_text', target: { role: 'heading', name: 'Sign in' }, expected: 'Wrong heading', timeout: 100 },
        ],
      },
      tools,
    );
    expect(assertionFailure.ok).toBe(false);
    expect(assertionFailure.failureKind).toBe('assertion');
  });

  test('replays the repro case', async ({ page }, testInfo) => {
    const repro = await loadReproCase(reproFile, process.env.BASE_URL);

    const tools = new BrowserTools(page, {
      artifactsDir: testInfo.outputDir,
      defaultTimeout: 15_000,
      captureOnFailure: true,
    });

    const result = await runReproCase(page, repro, tools);

    // Attach diagnostics to the Playwright report for debugging.
    await testInfo.attach('diagnostics.json', {
      body: JSON.stringify(result.diagnostics, null, 2),
      contentType: 'application/json',
    });

    if (!result.ok) {
      // Attach captured artifact paths (the files themselves are in outputDir).
      await testInfo.attach('repro-failure.txt', {
        body: [
          `Repro: ${repro.name}`,
          `Failed step: ${result.failedStepIndex ?? 'unknown'}`,
          `Error: ${result.error ?? 'unknown'}`,
          `Screenshot: ${result.artifacts?.screenshot ?? '(none)'}`,
          `DOM snapshot: ${result.artifacts?.domSnapshot ?? '(none)'}`,
        ].join('\n'),
        contentType: 'text/plain',
      });
    }

    // For red-case repros, only a failed explicit assertion confirms reproduction;
    // setup and action failures are not evidence that the bug was observed.
    if (repro.expectRepro) {
      expect(
        result.failureKind,
        `Expected an assertion failure to reproduce the bug.\n${result.error ?? ''}`,
      ).toBe('assertion');
      return;
    }

    // Default: the repro should complete cleanly (bug is fixed / flow is healthy).
    expect(result.ok, result.error).toBe(true);

    // Also assert no unexpected console/page/network failures were observed.
    // (The example repro uses a local fixture so this should be clean.)
    expect(result.diagnostics.pageErrors, 'uncaught page errors').toEqual([]);
    const severeConsole = result.diagnostics.consoleErrors.filter((e) => e.type === 'error');
    expect(severeConsole, 'console errors').toEqual([]);
    const failed = result.diagnostics.failedRequests.filter((r) => (r.status ?? 0) >= 400 || r.failure);
    expect(failed, 'failed network requests (4xx/5xx)').toEqual([]);
  });
});
