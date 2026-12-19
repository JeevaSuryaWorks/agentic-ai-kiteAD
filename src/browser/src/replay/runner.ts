import { expect, type Page } from '@playwright/test';
import { BrowserTools } from '../actions';
import type { ReproCase, ReproStep } from './repro';

export interface RunReproResult {
  ok: boolean;
  failedStepIndex?: number;
  failureKind?: 'action' | 'assertion';
  error?: string;
  diagnostics: ReturnType<BrowserTools['getDiagnostics']>;
  artifacts?: { screenshot?: string; domSnapshot?: string };
}

class ReproAssertionFailure extends Error {
  constructor(error: unknown) {
    super(error instanceof Error ? error.message : String(error));
    this.name = 'ReproAssertionFailure';
  }
}

/**
 * Execute a ReproCase deterministically using BrowserTools.
 *
 * - Fails fast on the first action/assertion error.
 * - Captures screenshot + DOM snapshot on failure (via BrowserTools).
 * - Returns diagnostics so tests can assert "no console errors / no 4xx-5xx".
 */
export async function runReproCase(page: Page, repro: ReproCase, tools: BrowserTools): Promise<RunReproResult> {
  for (let i = 0; i < repro.steps.length; i++) {
    const step = repro.steps[i];
    const action = step?.action ?? 'unknown';
    const label = `[step ${i + 1}/${repro.steps.length}] ${action}${step?.note ? ` - ${step.note}` : ''}`;
    try {
      if (!step) throw new Error(`Missing repro step at index ${i}`);
      await runStep(page, repro, step, tools);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      // Ensure we have a failure bundle even when the error came from expect()
      let artifacts: { screenshot?: string; domSnapshot?: string } | undefined;
      try {
        const cap = await tools.captureArtifacts(`repro-step-${i + 1}-${action}`);
        artifacts = { screenshot: cap.screenshot, domSnapshot: cap.domSnapshot };
      } catch {
        // ignore secondary capture failures
      }
      return {
        ok: false,
        failedStepIndex: i,
        failureKind: err instanceof ReproAssertionFailure ? 'assertion' : 'action',
        error: `${label}: ${message}`,
        diagnostics: tools.getDiagnostics(),
        artifacts,
      };
    }
  }

  return { ok: true, diagnostics: tools.getDiagnostics() };
}

async function runStep(page: Page, repro: ReproCase, step: ReproStep, tools: BrowserTools): Promise<void> {
  const timeout = step.timeout;

  switch (step.action) {
    case 'navigate': {
      if (!step.url) throw new Error('navigate step requires url');
      const url = resolveUrl(step.url, repro.baseURL);
      const res = await tools.navigate(url, { timeout });
      if (!res.ok) throw new Error(res.error || 'navigate failed');
      return;
    }
    case 'click': {
      if (!step.target) throw new Error('click step requires target');
      const res = await tools.click(step.target, { timeout });
      if (!res.ok) throw new Error(res.error || 'click failed');
      return;
    }
    case 'type': {
      if (!step.target) throw new Error('type step requires target');
      if (step.text === undefined) throw new Error('type step requires text');
      const res = await tools.type(step.target, step.text, {
        timeout,
        clear: step.clear,
        pressEnter: step.pressEnter,
      });
      if (!res.ok) throw new Error(res.error || 'type failed');
      return;
    }
    case 'select': {
      if (!step.target) throw new Error('select step requires target');
      const res = await tools.select(step.target, {
        timeout,
        values: step.values,
        labels: step.labels,
        indexes: step.indexes,
      });
      if (!res.ok) throw new Error(res.error || 'select failed');
      return;
    }
    case 'hover': {
      if (!step.target) throw new Error('hover step requires target');
      const res = await tools.hover(step.target, { timeout });
      if (!res.ok) throw new Error(res.error || 'hover failed');
      return;
    }
    case 'scroll': {
      const res = await tools.scroll({
        timeout,
        target: step.target,
        x: step.x,
        y: step.y,
        deltaX: step.deltaX,
        deltaY: step.deltaY,
      });
      if (!res.ok) throw new Error(res.error || 'scroll failed');
      return;
    }
    case 'press_key': {
      if (!step.key) throw new Error('press_key step requires key');
      const res = await tools.pressKey(step.key, { timeout, target: step.target });
      if (!res.ok) throw new Error(res.error || 'press_key failed');
      return;
    }
    case 'wait': {
      if (step.target) {
        const res = await tools.wait(step.target, { timeout, state: step.state });
        if (!res.ok) throw new Error(res.error || 'wait failed');
        return;
      }
      const ms = step.ms ?? 500;
      const res = await tools.wait(ms, { timeout });
      if (!res.ok) throw new Error(res.error || 'wait failed');
      return;
    }
    case 'assert_text': {
      if (!step.target) throw new Error('assert_text step requires target');
      if (step.expected === undefined) throw new Error('assert_text step requires expected');
      await runAssertion(() =>
        tools.assert(`text:${step.expected}`, async () => {
          const locator = tools.resolve(step.target!);
          await expect(locator).toContainText(step.expected!, { timeout: timeout ?? 10_000 });
        }),
      );
      return;
    }
    case 'assert_visible': {
      if (!step.target) throw new Error('assert_visible step requires target');
      await runAssertion(() =>
        tools.assert(`visible:${String(step.target)}`, async () => {
          const locator = tools.resolve(step.target!);
          await expect(locator).toBeVisible({ timeout: timeout ?? 10_000 });
        }),
      );
      return;
    }
    case 'assert_url': {
      if (step.expected === undefined) throw new Error('assert_url step requires expected');
      await runAssertion(() =>
        tools.assert(`url:${step.expected}`, async () => {
          await expect(page).toHaveURL(new RegExp(escapeRegExp(step.expected!)), { timeout: timeout ?? 10_000 });
        }),
      );
      return;
    }
    default: {
      const _exhaustive: never = step.action;
      throw new Error(`Unsupported repro action: ${String(_exhaustive)}`);
    }
  }
}

async function runAssertion(assertion: () => Promise<unknown>): Promise<void> {
  try {
    await assertion();
  } catch (err) {
    throw new ReproAssertionFailure(err);
  }
}

function resolveUrl(url: string, baseURL?: string): string {
  if (/^(https?:|file:|data:|about:|chrome:)/i.test(url)) return url;

  if (baseURL && /^(https?:|file:)/i.test(baseURL)) {
    return new URL(url, baseURL).toString();
  }

  // Relative/absolute filesystem path: resolve against the repro directory.
  if (baseURL) {
    const path = require('path') as typeof import('path');
    const abs = path.isAbsolute(url) ? url : path.resolve(baseURL, url);
    return pathToFileUrl(abs);
  }

  // No baseURL: if it looks like a local path, convert to file URL.
  const path = require('path') as typeof import('path');
  if (path.isAbsolute(url) || /^[.]{1,2}[\\/]/.test(url)) {
    return pathToFileUrl(path.resolve(url));
  }
  return url;
}

function pathToFileUrl(p: string): string {
  const path = require('path') as typeof import('path');
  const abs = path.resolve(p).replace(/\\/g, '/');
  // Windows drive letter paths need a leading slash: /C:/...
  if (/^[a-zA-Z]:\//.test(abs)) return `file:///${abs}`;
  return `file://${abs}`;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
