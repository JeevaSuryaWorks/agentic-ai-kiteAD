import fs from 'fs';
import path from 'path';
import type { Page, Request, Response } from '@playwright/test';
import type { ConsoleEntry, DiagnosticsSnapshot, NetworkFailureEntry, PageErrorEntry } from './types';

function ts(): string {
  return new Date().toISOString();
}

function safeName(input: string): string {
  return input
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 120) || 'artifact';
}

/**
 * Collects console errors, uncaught page exceptions, and failed network
 * requests (HTTP 4xx/5xx or transport failures) for a Playwright Page.
 *
 * Attach once per page via `Diagnostics.attach(page)`.
 */
export class Diagnostics {
  readonly consoleErrors: ConsoleEntry[] = [];
  readonly pageErrors: PageErrorEntry[] = [];
  readonly failedRequests: NetworkFailureEntry[] = [];
  readonly artifactsDir: string;

  private attached = false;

  constructor(artifactsDir: string) {
    this.artifactsDir = artifactsDir;
  }

  static attach(page: Page, artifactsDir: string): Diagnostics {
    const diag = new Diagnostics(artifactsDir);
    diag.bind(page);
    return diag;
  }

  bind(page: Page): void {
    if (this.attached) return;
    this.attached = true;

    page.on('console', (msg) => {
      if (msg.type() !== 'error' && msg.type() !== 'assert') return;
      const loc = msg.location();
      this.consoleErrors.push({
        type: msg.type(),
        text: msg.text(),
        location: loc.url ? `${loc.url}:${loc.lineNumber}:${loc.columnNumber}` : undefined,
        timestamp: ts(),
      });
    });

    page.on('pageerror', (err) => {
      this.pageErrors.push({
        message: err.message,
        stack: err.stack,
        timestamp: ts(),
      });
    });

    // HTTP error responses (4xx/5xx)
    page.on('response', (response: Response) => {
      const status = response.status();
      if (status < 400) return;
      const req = response.request();
      this.failedRequests.push({
        url: response.url(),
        method: req.method(),
        status,
        statusText: response.statusText(),
        resourceType: req.resourceType(),
        timestamp: ts(),
      });
    });

    // Transport-level failures (DNS, aborted, connection refused, etc.)
    page.on('requestfailed', (request: Request) => {
      // Avoid double-recording: responses with 4xx/5xx are already captured above.
      // requestfailed also fires for some of those; dedupe by url+status absence.
      const failure = request.failure()?.errorText;
      const already = this.failedRequests.some(
        (e) => e.url === request.url() && e.method === request.method() && e.status !== undefined,
      );
      if (already) return;
      this.failedRequests.push({
        url: request.url(),
        method: request.method(),
        failure,
        resourceType: request.resourceType(),
        timestamp: ts(),
      });
    });
  }

  snapshot(): DiagnosticsSnapshot {
    return {
      consoleErrors: [...this.consoleErrors],
      pageErrors: [...this.pageErrors],
      failedRequests: [...this.failedRequests],
    };
  }

  reset(): void {
    this.consoleErrors.length = 0;
    this.pageErrors.length = 0;
    this.failedRequests.length = 0;
  }

  /** True when any captured issue matches a "real" failure worth flagging. */
  hasProblems(opts: { ignoreConsole?: RegExp[]; ignoreNetwork?: RegExp[] } = {}): boolean {
    const ignoreConsole = opts.ignoreConsole ?? [];
    const ignoreNetwork = opts.ignoreNetwork ?? [];

    const consoleBad = this.consoleErrors.some(
      (e) => !ignoreConsole.some((r) => r.test(e.text)),
    );
    const netBad = this.failedRequests.some(
      (e) => !ignoreNetwork.some((r) => r.test(e.url)),
    );
    return consoleBad || this.pageErrors.length > 0 || netBad;
  }

  private ensureDir(): void {
    fs.mkdirSync(this.artifactsDir, { recursive: true });
  }

  /** Capture a full-page screenshot and return the saved file path. */
  async captureScreenshot(page: Page, label: string): Promise<string> {
    this.ensureDir();
    const file = path.join(this.artifactsDir, `${Date.now()}-${safeName(label)}.png`);
    try {
      await page.screenshot({ path: file, fullPage: true });
    } catch {
      // Last-resort: viewport-only screenshot if fullPage fails (e.g. very large page)
      await page.screenshot({ path: file, fullPage: false });
    }
    return file;
  }

  /**
   * Capture a DOM snapshot (HTML) plus a small JSON summary of diagnostics.
   * Returns paths to the written files.
   */
  async captureDomSnapshot(page: Page, label: string): Promise<{ html: string; summary: string }> {
    this.ensureDir();
    const base = path.join(this.artifactsDir, `${Date.now()}-${safeName(label)}`);
    const htmlPath = `${base}.html`;
    const summaryPath = `${base}.json`;

    let html = '';
    try {
      html = await page.content();
    } catch (err) {
      html = `<!-- failed to capture DOM: ${String(err)} -->`;
    }

    const summary = {
      capturedAt: ts(),
      url: page.url(),
      title: await page.title().catch(() => ''),
      diagnostics: this.snapshot(),
    };

    fs.writeFileSync(htmlPath, html, 'utf-8');
    fs.writeFileSync(summaryPath, JSON.stringify(summary, null, 2), 'utf-8');
    return { html: htmlPath, summary: summaryPath };
  }

  /** Capture both screenshot and DOM snapshot (the standard failure bundle). */
  async captureFailureArtifacts(
    page: Page,
    label: string,
  ): Promise<{ screenshot: string; domSnapshot: string; summary: string }> {
    const [screenshot, dom] = await Promise.all([
      this.captureScreenshot(page, label),
      this.captureDomSnapshot(page, label),
    ]);
    return { screenshot, domSnapshot: dom.html, summary: dom.summary };
  }
}
