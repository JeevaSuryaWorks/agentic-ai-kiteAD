import { createServer } from 'http';
import path from 'path';
import { test, expect } from '@playwright/test';
import { BrowserTools } from '../src/actions';

const fixtureUrl = () => 'file:///' + path.resolve(__dirname, 'fixtures/login.html').replace(/\\/g, '/');

test.describe('BrowserTools smoke (local fixture)', () => {
  test('navigates, types, selects, clicks, scrolls, presses keys; captures diagnostics', async ({ page }, testInfo) => {
    const tools = new BrowserTools(page, {
      artifactsDir: testInfo.outputDir,
      defaultTimeout: 10_000,
      captureOnFailure: true,
    });

    // navigate
    const nav = await tools.navigate(fixtureUrl());
    expect(nav.ok, nav.error).toBe(true);
    expect(nav.data?.url).toContain('login.html');

    // assert visible (role-first locator)
    await tools.assert('heading-visible', async () => {
      await expect(tools.resolve({ role: 'heading', name: 'Sign in' })).toBeVisible();
    });

    // type (label locators)
    const typeEmail = await tools.type({ label: 'Email' }, 'qa@example.com');
    expect(typeEmail.ok, typeEmail.error).toBe(true);

    const typePw = await tools.type({ label: 'Password' }, 'hunter2!');
    expect(typePw.ok, typePw.error).toBe(true);

    // select
    const sel = await tools.select({ label: 'Role' }, { labels: ['Admin'] });
    expect(sel.ok, sel.error).toBe(true);
    expect(sel.data?.selected).toContain('admin');

    // hover
    const hov = await tools.hover({ role: 'button', name: 'Sign in' });
    expect(hov.ok, hov.error).toBe(true);

    // click
    const click = await tools.click({ role: 'button', name: 'Sign in' });
    expect(click.ok, click.error).toBe(true);

    // assert text
    await tools.assert('welcome-message', async () => {
      await expect(tools.resolve({ testId: 'status' })).toContainText('Welcome, qa@example.com (admin)');
    });

    // scroll down then scroll target into view
    const scroll = await tools.scroll({ deltaY: 800 });
    expect(scroll.ok, scroll.error).toBe(true);

    const scrollToFooter = await tools.scroll({ target: { text: 'Footer note for scroll tests.' } });
    expect(scrollToFooter.ok, scrollToFooter.error).toBe(true);
    await expect(tools.resolve({ text: 'Footer note for scroll tests.' })).toBeVisible();

    // press_key (focus email and press End)
    await tools.click({ label: 'Email' });
    const press = await tools.pressKey('End');
    expect(press.ok, press.error).toBe(true);

    // wait for a locator
    const waitRes = await tools.wait({ role: 'heading', name: 'Sign in' }, { state: 'visible' });
    expect(waitRes.ok, waitRes.error).toBe(true);

    // Diagnostics: clean page should have no errors / failed requests
    const diag = tools.getDiagnostics();
    expect(diag.pageErrors).toEqual([]);
    expect(diag.consoleErrors.filter((e) => e.type === 'error')).toEqual([]);
    // The only requests are the file:// navigation; no 4xx/5xx expected.
    const bad = diag.failedRequests.filter((r) => (r.status ?? 0) >= 400 || r.failure);
    expect(bad).toEqual([]);
  });

  test('captures console errors, uncaught exceptions, and failed network requests', async ({ page }, testInfo) => {
    const tools = new BrowserTools(page, {
      artifactsDir: testInfo.outputDir,
      captureOnFailure: true,
    });

    await tools.navigate(fixtureUrl());

    // Trigger console error
    await page.evaluate(() => (window as any).__emitConsoleError('boom from console'));
    // Trigger uncaught exception
    await page.evaluate(() => (window as any).__emitUncaught());
    const server = createServer((_request, response) => {
      response.writeHead(404, {
        'access-control-allow-origin': '*',
        'content-type': 'text/plain',
      });
      response.end('not found');
    });
    await new Promise<void>((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', resolve);
    });

    try {
      const address = server.address();
      if (!address || typeof address === 'string') throw new Error('Failed to start local HTTP test server');
      const fetchUrl = `http://127.0.0.1:${address.port}/definitely-missing-resource-404`;
      const status = await page.evaluate(
        (url) => (window as any).__fetch404(url).then((response: Response) => response.status),
        fetchUrl,
      );
      expect(status).toBe(404);

      const diag = tools.getDiagnostics();
      expect(diag.consoleErrors.some((e) => e.text.includes('boom from console'))).toBe(true);
      expect(diag.pageErrors.some((e) => e.message.includes('fixture uncaught exception'))).toBe(true);
      expect(diag.failedRequests.some((r) => r.status === 404 && r.url.includes('definitely-missing-resource-404'))).toBe(true);

      // Manual artifact capture also works.
      const artifacts = await tools.captureArtifacts('manual-diagnostics-capture');
      expect(artifacts.screenshot).toContain('.png');
      expect(artifacts.domSnapshot).toContain('.html');
    } finally {
      await new Promise<void>((resolve, reject) => {
        server.close((error) => (error ? reject(error) : resolve()));
      });
    }
  });

  test('captures screenshot + DOM snapshot on action failure', async ({ page }, testInfo) => {
    const tools = new BrowserTools(page, {
      artifactsDir: testInfo.outputDir,
      defaultTimeout: 1000,
      captureOnFailure: true,
    });

    await tools.navigate(fixtureUrl());

    const res = await tools.click({ role: 'button', name: 'Does not exist' }, { timeout: 500 });
    expect(res.ok).toBe(false);
    expect(res.error).toBeTruthy();
    expect(res.artifacts?.screenshot).toBeTruthy();
    expect(res.artifacts?.domSnapshot).toBeTruthy();

    // The files should exist on disk (Playwright gives us a real output dir).
    const fs = await import('fs');
    expect(fs.existsSync(res.artifacts!.screenshot!)).toBe(true);
    expect(fs.existsSync(res.artifacts!.domSnapshot!)).toBe(true);
  });
});
