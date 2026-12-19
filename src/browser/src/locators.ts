import type { Locator, Page } from '@playwright/test';
import type { LocatorDescriptor, LocatorInput } from './types';

function isLocator(value: unknown): value is Locator {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as Locator).click === 'function' &&
    typeof (value as Locator).locator === 'function'
  );
}

/**
 * Resolve a LocatorInput into a Playwright Locator.
 *
 * Resolution priority (most to least resilient):
 *   1. role (+ accessible name)  — matches how users/assistive tech see the page
 *   2. label / placeholder / alt / title / text — user-visible semantics
 *   3. testId                    — explicit test contract
 *   4. css / xpath               — last resort (brittle; prefer above)
 *
 * String inputs:
 *   - "role=button[name='Save']"  (small DSL, see parseLocatorString)
 *   - "text=..." / "label=..." / "placeholder=..." / "testid=..."
 *   - "css=..." / "xpath=..."
 *   - otherwise treated as CSS (escape hatch) but callers should prefer descriptors.
 */
export function resolveLocator(page: Page, input: LocatorInput): Locator {
  if (isLocator(input)) return input;

  if (typeof input === 'string') {
    return resolveLocator(page, parseLocatorString(input));
  }

  const d = input as LocatorDescriptor;

  if ('role' in d) {
    const options: { name?: string | RegExp; exact?: boolean } = {};
    if (d.name !== undefined) options.name = d.name;
    if (d.exact !== undefined) options.exact = d.exact;
    return page.getByRole(d.role, options);
  }
  if ('label' in d) {
    return page.getByLabel(d.label, { exact: d.exact });
  }
  if ('placeholder' in d) {
    return page.getByPlaceholder(d.placeholder, { exact: d.exact });
  }
  if ('text' in d) {
    return page.getByText(d.text, { exact: d.exact });
  }
  if ('altText' in d) {
    return page.getByAltText(d.altText, { exact: d.exact });
  }
  if ('title' in d) {
    return page.getByTitle(d.title, { exact: d.exact });
  }
  if ('testId' in d) {
    return page.getByTestId(d.testId);
  }
  if ('css' in d) {
    return page.locator(d.css);
  }
  if ('xpath' in d) {
    return page.locator(`xpath=${d.xpath}`);
  }

  throw new Error(`Unsupported locator descriptor: ${JSON.stringify(input)}`);
}

/**
 * Parse a compact string locator DSL into a descriptor.
 *
 * Supported forms:
 *   role=button[name="Save"]
 *   role=link[name=/learn more/i]
 *   label=Email
 *   placeholder=Search...
 *   text=Sign in
 *   alt=Company logo
 *   title=Close
 *   testid=submit-btn
 *   css=.my-class
 *   xpath=//div[@id='x']
 *
 * Anything else falls back to CSS for compatibility (with a console-worthy note
 * in the returned descriptor shape: caller can log/validate).
 */
export function parseLocatorString(raw: string): LocatorDescriptor {
  const s = raw.trim();

  const roleMatch = s.match(/^role=([a-z]+)(?:\[(.*)\])?$/i);
  if (roleMatch) {
    const roleValue = roleMatch[1];
    if (!roleValue) throw new Error(`Invalid role locator: ${s}`);
    const role = roleValue.toLowerCase() as Parameters<Page['getByRole']>[0];
    const attrs = roleMatch[2];
    if (!attrs) return { role };
    const nameMatch = attrs.match(/^name\s*=\s*(.+)$/i);
    const nameValue = nameMatch?.[1];
    if (nameValue) {
      return { role, name: parseStringOrRegex(nameValue) };
    }
    return { role };
  }

  const prefix = (name: string) => s.toLowerCase().startsWith(name + '=');
  const value = () => s.slice(s.indexOf('=') + 1);

  if (prefix('label')) return { label: parseStringOrRegex(value()) };
  if (prefix('placeholder')) return { placeholder: parseStringOrRegex(value()) };
  if (prefix('text')) return { text: parseStringOrRegex(value()) };
  if (prefix('alt')) return { altText: parseStringOrRegex(value()) };
  if (prefix('title')) return { title: parseStringOrRegex(value()) };
  if (prefix('testid')) return { testId: parseStringOrRegex(value()) };
  if (prefix('css')) return { css: value() };
  if (prefix('xpath')) return { xpath: value() };

  // Fallback: treat as CSS selector. This keeps the system usable but is
  // explicitly the least-preferred option.
  return { css: s };
}

function parseStringOrRegex(raw: string): string | RegExp {
  const trimmed = raw.trim();
  // /pattern/flags
  const re = trimmed.match(/^\/(.+)\/([gimsuy]*)$/);
  if (re?.[1] !== undefined) {
    return new RegExp(re[1], re[2] ?? '');
  }
  // quoted string
  const quoted = trimmed.match(/^(['"])(.*)\1$/);
  if (quoted) return quoted[2] ?? '';
  return trimmed;
}

/**
 * Describe a locator input for logs/artifacts (human-readable, stable).
 */
export function describeLocator(input: LocatorInput): string {
  if (isLocator(input)) return '<Locator>';
  if (typeof input === 'string') return input;
  return JSON.stringify(input);
}

/**
 * Heuristic: is this locator using a resilient strategy?
 * Useful for linting agent-generated steps.
 */
export function isResilientLocator(input: LocatorInput): boolean {
  if (typeof input === 'string') {
    const d = parseLocatorString(input);
    return !('css' in d) && !('xpath' in d);
  }
  if (isLocator(input)) return true; // unknown, assume caller was deliberate
  return !('css' in input) && !('xpath' in input);
}
