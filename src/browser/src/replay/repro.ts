import type { LocatorDescriptor } from '../types';

/**
 * A deterministic repro description that can be replayed by the replay runner.
 *
 * Keep steps explicit and ordered. Prefer resilient locator descriptors
 * (role/label/text/testId) over CSS.
 */
export interface ReproStep {
  action: 'navigate' | 'click' | 'type' | 'select' | 'hover' | 'scroll' | 'press_key' | 'wait' | 'assert_text' | 'assert_visible' | 'assert_url';
  /** navigate */
  url?: string;
  /** locator-based actions */
  target?: LocatorDescriptor | string;
  /** type */
  text?: string;
  clear?: boolean;
  pressEnter?: boolean;
  /** select */
  values?: string | string[];
  labels?: string | string[];
  indexes?: number | number[];
  /** scroll */
  x?: number;
  y?: number;
  deltaX?: number;
  deltaY?: number;
  /** press_key */
  key?: string;
  /** wait */
  ms?: number;
  state?: 'visible' | 'hidden' | 'attached' | 'detached';
  /** assertions */
  expected?: string;
  /** optional per-step timeout */
  timeout?: number;
  /** human note for the report */
  note?: string;
}

export interface ReproCase {
  name: string;
  /** Base URL for relative navigate targets. */
  baseURL?: string;
  /** Steps to execute in order. */
  steps: ReproStep[];
  /**
   * Set true for a red-case repro; the replay passes only when an explicit
   * assertion step fails (not when setup or an action fails).
   */
  expectRepro?: boolean;
  /** Internal: absolute path the case was loaded from (used to resolve relative URLs). */
  _sourcePath?: string;
}

/**
 * Load a repro case from a JSON file path (Node runtime).
 */
export async function loadReproCase(filePath: string, defaultBaseURL?: string): Promise<ReproCase> {
  const fs = await import('fs');
  const path = await import('path');
  const abs = path.resolve(filePath);
  const raw = fs.readFileSync(abs, 'utf-8');
  const parsed = JSON.parse(raw) as ReproCase;
  validateReproCase(parsed, abs);
  parsed._sourcePath = abs;
  // Default baseURL: directory of the repro file, so relative paths work.
  if (!parsed.baseURL) {
    parsed.baseURL = defaultBaseURL ?? path.dirname(abs);
  }
  return parsed;
}

export function validateReproCase(value: unknown, source = '<inline>'): asserts value is ReproCase {
  if (!value || typeof value !== 'object') throw new Error(`Invalid repro case (${source}): not an object`);
  const v = value as Record<string, unknown>;
  if (typeof v.name !== 'string' || !v.name) throw new Error(`Invalid repro case (${source}): missing name`);
  if (!Array.isArray(v.steps) || v.steps.length === 0) throw new Error(`Invalid repro case (${source}): steps must be a non-empty array`);
  if (v.baseURL !== undefined && (typeof v.baseURL !== 'string' || !v.baseURL.trim())) {
    throw new Error(`Invalid repro case (${source}): baseURL must be a non-empty string`);
  }
  if (v.expectRepro !== undefined && typeof v.expectRepro !== 'boolean') {
    throw new Error(`Invalid repro case (${source}): expectRepro must be a boolean`);
  }
  const actions = new Set<ReproStep['action']>([
    'navigate',
    'click',
    'type',
    'select',
    'hover',
    'scroll',
    'press_key',
    'wait',
    'assert_text',
    'assert_visible',
    'assert_url',
  ]);
  for (let i = 0; i < v.steps.length; i++) {
    const step = v.steps[i] as Record<string, unknown>;
    if (!step || typeof step !== 'object' || typeof step.action !== 'string') {
      throw new Error(`Invalid repro case (${source}): step ${i} is missing an action`);
    }
    if (!actions.has(step.action as ReproStep['action'])) {
      throw new Error(`Invalid repro case (${source}): step ${i} has unsupported action "${step.action}"`);
    }
  }
}
