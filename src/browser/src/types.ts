import type { Locator, Page } from '@playwright/test';

/** A resilient locator description. Prefer role/text over raw CSS. */
export type LocatorDescriptor =
  | { role: Parameters<Page['getByRole']>[0]; name?: string | RegExp; exact?: boolean }
  | { label: string | RegExp; exact?: boolean }
  | { placeholder: string | RegExp; exact?: boolean }
  | { text: string | RegExp; exact?: boolean }
  | { altText: string | RegExp; exact?: boolean }
  | { title: string | RegExp; exact?: boolean }
  | { testId: string | RegExp }
  | { css: string }
  | { xpath: string };

export type LocatorInput = LocatorDescriptor | string | Locator;

export interface ActionOptions {
  /** Per-action timeout in ms (falls back to Playwright defaults). */
  timeout?: number;
  /** Capture a screenshot before the action (in addition to failure capture). */
  screenshotBefore?: boolean;
  /** Capture a screenshot after the action. */
  screenshotAfter?: boolean;
}

export interface NavigateOptions extends ActionOptions {
  waitUntil?: 'load' | 'domcontentloaded' | 'networkidle' | 'commit';
}

export interface TypeOptions extends ActionOptions {
  clear?: boolean;
  delay?: number; // per-character delay (ms)
  pressEnter?: boolean;
}

export interface SelectOptions extends ActionOptions {
  /** Select by value, label, or index (depending on which field is provided). */
  values?: string | string[];
  labels?: string | string[];
  indexes?: number | number[];
}

export interface WaitOptions extends ActionOptions {
  state?: 'visible' | 'hidden' | 'attached' | 'detached';
}

export interface ScrollOptions extends ActionOptions {
  /** Scroll the page (default) or a specific target. */
  target?: LocatorInput;
  /** Absolute scroll-to coordinates (page scroll only). */
  x?: number;
  y?: number;
  /** Scroll by a delta (page scroll only). */
  deltaX?: number;
  deltaY?: number;
}

export interface ConsoleEntry {
  type: string;
  text: string;
  location?: string;
  timestamp: string;
}

export interface PageErrorEntry {
  message: string;
  stack?: string;
  timestamp: string;
}

export interface NetworkFailureEntry {
  url: string;
  method: string;
  status?: number;
  statusText?: string;
  failure?: string;
  resourceType?: string;
  timestamp: string;
}

export interface DiagnosticsSnapshot {
  consoleErrors: ConsoleEntry[];
  pageErrors: PageErrorEntry[];
  failedRequests: NetworkFailureEntry[];
}

export interface ActionResult<T = void> {
  ok: boolean;
  action: string;
  details?: Record<string, unknown>;
  data?: T;
  durationMs: number;
  error?: string;
  artifacts?: {
    screenshot?: string;
    domSnapshot?: string;
  };
}
