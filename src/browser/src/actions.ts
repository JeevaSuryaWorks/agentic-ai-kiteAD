import type { Locator, Page } from '@playwright/test';
import { Diagnostics } from './diagnostics';
import { describeLocator, resolveLocator } from './locators';
import type {
  ActionOptions,
  ActionResult,
  LocatorInput,
  NavigateOptions,
  ScrollOptions,
  SelectOptions,
  TypeOptions,
  WaitOptions,
} from './types';

export interface BrowserToolsOptions {
  /** Where screenshots/DOM snapshots are written. */
  artifactsDir: string;
  /** Default timeout for actions (ms). */
  defaultTimeout?: number;
  /** Capture a screenshot before every action (verbose; off by default). */
  screenshotOnAction?: boolean;
  /** Auto-capture screenshot+DOM on any action failure (default: true). */
  captureOnFailure?: boolean;
  /** Console error patterns to ignore when evaluating diagnostics. */
  ignoreConsole?: RegExp[];
  /** Network URL patterns to ignore when evaluating diagnostics. */
  ignoreNetwork?: RegExp[];
}

/**
 * Reliable, observable browser actions for agent use.
 *
 * Every action:
 * - uses safe locator resolution (role/text-first)
 * - has deterministic waiting semantics
 * - captures screenshot + DOM snapshot on failure
 * - returns a structured ActionResult (never throws unless you want it to)
 */
export class BrowserTools {
  readonly page: Page;
  readonly diagnostics: Diagnostics;
  readonly options: Required<
    Pick<BrowserToolsOptions, 'defaultTimeout' | 'screenshotOnAction' | 'captureOnFailure'>
  > &
    Pick<BrowserToolsOptions, 'ignoreConsole' | 'ignoreNetwork'> & { artifactsDir: string };

  constructor(page: Page, options: BrowserToolsOptions) {
    this.page = page;
    this.diagnostics = Diagnostics.attach(page, options.artifactsDir);
    this.options = {
      artifactsDir: options.artifactsDir,
      defaultTimeout: options.defaultTimeout ?? 15_000,
      screenshotOnAction: options.screenshotOnAction ?? false,
      captureOnFailure: options.captureOnFailure ?? true,
      ignoreConsole: options.ignoreConsole,
      ignoreNetwork: options.ignoreNetwork,
    };
  }

  /** Expose a snapshot of collected diagnostics. */
  getDiagnostics() {
    return this.diagnostics.snapshot();
  }

  /** Reset collected diagnostics (e.g. between test steps). */
  resetDiagnostics(): void {
    this.diagnostics.reset();
  }

  // ---------------------------------------------------------------------------
  // Core actions
  // ---------------------------------------------------------------------------

  async navigate(url: string, options: NavigateOptions = {}): Promise<ActionResult<{ url: string; status?: number }>> {
    return this.run('navigate', { url }, async () => {
      const response = await this.page.goto(url, {
        waitUntil: options.waitUntil ?? 'domcontentloaded',
        timeout: options.timeout ?? this.options.defaultTimeout,
      });
      // Wait for network to quiet down a bit so SPA hydration settles.
      await this.page.waitForLoadState('load', { timeout: Math.min(options.timeout ?? 5000, 5000) }).catch(() => {});
      return { url: this.page.url(), status: response?.status() };
    }, options);
  }

  async click(target: LocatorInput, options: ActionOptions = {}): Promise<ActionResult> {
    return this.run('click', { target: describeLocator(target) }, async () => {
      const locator = this.resolve(target);
      await locator.waitFor({ state: 'visible', timeout: options.timeout ?? this.options.defaultTimeout });
      await locator.click({ timeout: options.timeout ?? this.options.defaultTimeout });
    }, options);
  }

  async type(target: LocatorInput, text: string, options: TypeOptions = {}): Promise<ActionResult> {
    return this.run('type', { target: describeLocator(target), textLength: text.length }, async () => {
      const locator = this.resolve(target);
      const timeout = options.timeout ?? this.options.defaultTimeout;
      await locator.waitFor({ state: 'visible', timeout });

      const shouldClear = options.clear ?? true;
      if (options.delay !== undefined) {
        // pressSequentially appends, so clear first when requested.
        if (shouldClear) await locator.fill('', { timeout });
        await locator.pressSequentially(text, { delay: options.delay, timeout });
      } else {
        // fill() replaces existing content atomically.
        if (shouldClear) {
          await locator.fill(text, { timeout });
        } else {
          // Append without clearing.
          await locator.pressSequentially(text, { timeout });
        }
      }

      if (options.pressEnter) {
        await locator.press('Enter', { timeout });
      }
    }, options);
  }

  async select(target: LocatorInput, options: SelectOptions = {}): Promise<ActionResult<{ selected: string[] }>> {
    return this.run('select', { target: describeLocator(target), ...pick(options, ['values', 'labels', 'indexes']) }, async () => {
      const locator = this.resolve(target);
      const timeout = options.timeout ?? this.options.defaultTimeout;
      await locator.waitFor({ state: 'visible', timeout });
      let selected: string[];
      if (options.labels !== undefined) {
        const labels = Array.isArray(options.labels) ? options.labels : [options.labels];
        selected = await locator.selectOption(labels.map((label) => ({ label })), { timeout });
      } else if (options.indexes !== undefined) {
        const indexes = Array.isArray(options.indexes) ? options.indexes : [options.indexes];
        selected = await locator.selectOption(indexes.map((index) => ({ index })), { timeout });
      } else if (options.values !== undefined) {
        selected = await locator.selectOption(options.values as string | string[], { timeout });
      } else {
        throw new Error('select() requires one of: values, labels, or indexes');
      }
      return { selected };
    }, options);
  }

  async hover(target: LocatorInput, options: ActionOptions = {}): Promise<ActionResult> {
    return this.run('hover', { target: describeLocator(target) }, async () => {
      const locator = this.resolve(target);
      await locator.waitFor({ state: 'visible', timeout: options.timeout ?? this.options.defaultTimeout });
      await locator.hover({ timeout: options.timeout ?? this.options.defaultTimeout });
    }, options);
  }

  async scroll(options: ScrollOptions = {}): Promise<ActionResult> {
    const details: Record<string, unknown> = {};
    if (options.target) details.target = describeLocator(options.target);
    if (options.x !== undefined) details.x = options.x;
    if (options.y !== undefined) details.y = options.y;
    if (options.deltaX !== undefined) details.deltaX = options.deltaX;
    if (options.deltaY !== undefined) details.deltaY = options.deltaY;

    return this.run('scroll', details, async () => {
      if (options.target) {
        const locator = this.resolve(options.target);
        await locator.scrollIntoViewIfNeeded({ timeout: options.timeout ?? this.options.defaultTimeout });
        return;
      }
      if (options.x !== undefined || options.y !== undefined) {
        await this.page.evaluate(
          ({ x, y }) => window.scrollTo(x ?? window.scrollX, y ?? window.scrollY),
          { x: options.x, y: options.y },
        );
        return;
      }
      const dx = options.deltaX ?? 0;
      const dy = options.deltaY ?? 600;
      await this.page.mouse.wheel(dx, dy);
    }, options);
  }

  async pressKey(key: string, options: ActionOptions & { target?: LocatorInput } = {}): Promise<ActionResult> {
    return this.run('press_key', { key, target: options.target ? describeLocator(options.target) : undefined }, async () => {
      if (options.target) {
        const locator = this.resolve(options.target);
        await locator.waitFor({ state: 'visible', timeout: options.timeout ?? this.options.defaultTimeout });
        await locator.press(key, { timeout: options.timeout ?? this.options.defaultTimeout });
      } else {
        await this.page.keyboard.press(key);
      }
    }, options);
  }

  async wait(targetOrMs: LocatorInput | number, options: WaitOptions & { ms?: number } = {}): Promise<ActionResult> {
    if (typeof targetOrMs === 'number') {
      const ms = targetOrMs;
      return this.run('wait', { ms }, async () => {
        await this.page.waitForTimeout(ms);
      }, options);
    }
    // Also support wait(ms) via options.ms for uniform calling
    if (typeof targetOrMs === 'object' && targetOrMs === null) {
      // unreachable, but keeps types honest
    }
    return this.run('wait', { target: describeLocator(targetOrMs), state: options.state ?? 'visible' }, async () => {
      const locator = this.resolve(targetOrMs);
      await locator.waitFor({
        state: options.state ?? 'visible',
        timeout: options.timeout ?? this.options.defaultTimeout,
      });
    }, options);
  }

  // ---------------------------------------------------------------------------
  // Assertions with automatic failure capture
  // ---------------------------------------------------------------------------

  /**
   * Run an assertion. On failure (thrown by the assertion body), captures a
   * screenshot + DOM snapshot automatically and rethrows with artifact paths.
   */
  async assert<T>(name: string, fn: () => Promise<T> | T): Promise<T> {
    try {
      return await fn();
    } catch (err) {
      if (this.options.captureOnFailure) {
        const artifacts = await this.diagnostics.captureFailureArtifacts(this.page, `assert-${name}`);
        const message = err instanceof Error ? err.message : String(err);
        const enriched = new Error(
          `${message}\n[artifacts] screenshot=${artifacts.screenshot} dom=${artifacts.domSnapshot} summary=${artifacts.summary}`,
        );
        (enriched as Error & { cause?: unknown }).cause = err;
        throw enriched;
      }
      throw err;
    }
  }

  /**
   * Capture artifacts explicitly (e.g. on a custom check failure).
   */
  async captureArtifacts(label: string) {
    return this.diagnostics.captureFailureArtifacts(this.page, label);
  }

  // ---------------------------------------------------------------------------
  // Internal
  // ---------------------------------------------------------------------------

  resolve(input: LocatorInput): Locator {
    return resolveLocator(this.page, input);
  }

  private async run<T>(
    action: string,
    details: Record<string, unknown>,
    fn: () => Promise<T>,
    options: ActionOptions,
  ): Promise<ActionResult<T>> {
    const started = Date.now();
    try {
      if (options.screenshotBefore || this.options.screenshotOnAction) {
        await this.diagnostics.captureScreenshot(this.page, `${action}-before`).catch(() => {});
      }
      const data = await fn();
      if (options.screenshotAfter) {
        await this.diagnostics.captureScreenshot(this.page, `${action}-after`).catch(() => {});
      }
      return {
        ok: true,
        action,
        details,
        data,
        durationMs: Date.now() - started,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      const result: ActionResult<T> = {
        ok: false,
        action,
        details,
        durationMs: Date.now() - started,
        error: message,
      };
      if (this.options.captureOnFailure) {
        try {
          const artifacts = await this.diagnostics.captureFailureArtifacts(this.page, `fail-${action}`);
          result.artifacts = { screenshot: artifacts.screenshot, domSnapshot: artifacts.domSnapshot };
          result.error = `${message}\n[artifacts] screenshot=${artifacts.screenshot} dom=${artifacts.domSnapshot} summary=${artifacts.summary}`;
        } catch {
          // never mask the original failure
        }
      }
      return result;
    }
  }
}

function pick<T extends object, K extends keyof T>(obj: T, keys: K[]): Partial<Pick<T, K>> {
  const out: Partial<Pick<T, K>> = {};
  for (const k of keys) {
    if (obj[k] !== undefined) out[k] = obj[k];
  }
  return out;
}
