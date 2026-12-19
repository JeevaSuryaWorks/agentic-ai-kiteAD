# Browser QA Agent (Playwright)

Playwright-based browser automation toolkit for agentic QA/exploratory testing.
It provides reliable, observable actions, diagnostics capture, and a deterministic
replay runner for reproducing reported bugs.

## What’s included

- **Playwright setup** with **headless** (default) and **headed demo** modes.
- **Reliable tool actions**: `navigate`, `click`, `type`, `select`, `hover`, `scroll`, `press_key`, `wait`.
- **Diagnostics capture** (per page): console errors, uncaught page exceptions, failed network requests (4xx/5xx + transport failures).
- **Failure artifacts**: automatic screenshot + DOM snapshot (+ diagnostics JSON summary) on action failure or assertion failure.
- **Safe locator helper** preferring ARIA roles/text/labels over brittle CSS selectors (CSS/XPath supported as last-resort escape hatches).
- **Deterministic replay runner**: executes a JSON repro case as a Playwright spec to verify a bug actually reproduces.

## Layout

```
src/browser/
  playwright.config.ts      # headless/headed config (env-driven)
  package.json
  tsconfig.json
  src/
    actions.ts              # BrowserTools: reliable actions + failure capture
    diagnostics.ts          # console/pageerror/network listeners + artifact capture
    locators.ts             # role/text-first locator resolver (+ small string DSL)
    types.ts
    replay/
      repro.ts              # repro JSON schema + loader
      runner.ts             # deterministic step executor
  tests/
    smoke.spec.ts           # smoke tests against a local fixture
    fixtures/login.html     # local fixture page
    repro.spec.ts           # replay runner spec (reads REPRO_FILE)
  repros/
    bug-report.example.json # example deterministic repro case
  artifacts/                # screenshots/snapshots/reports (created at runtime)
```

## Setup

> Requires Node.js + npm and internet access to download Playwright browsers.

```powershell
cd src/browser
npm ci
npm run install:browsers
```

Node.js 22 or newer (below 27) is required. `npm ci` installs the exact
dependency versions committed in `package-lock.json`; `npm run check` runs the
strict TypeScript check and the Playwright suite.

## Run modes

```powershell
# Headless (default, fast/CI)
npm test

# Headed (visible browser)
npm run test:headed

# Demo mode (headed + slow motion)
npm run test:demo
```

Environment variables (see `playwright.config.ts`):

- `HEADLESS=false` — run with a visible browser window.
- `SLOWMO=250` — slow actions by N ms (nice for demos).
- `ARTIFACTS_DIR=...` — override artifacts output directory.
- `BASE_URL=...` — base URL for relative navigation (also used by replay).

Invalid `HEADLESS`, `SLOWMO`, or `BASE_URL` values fail fast during config load.
Retries are disabled so a transient pass cannot hide a failing bug replay.

## Using the action tools

```ts
import { BrowserTools } from './src';

const tools = new BrowserTools(page, {
  artifactsDir: 'artifacts',
  captureOnFailure: true, // screenshot + DOM snapshot on failure
});

await tools.navigate('https://example.com');
await tools.type({ label: 'Email' }, 'qa@example.com');
await tools.type({ label: 'Password' }, 'hunter2!', { pressEnter: false });
await tools.select({ label: 'Role' }, { labels: ['Admin'] });
await tools.click({ role: 'button', name: 'Sign in' });
await tools.wait({ text: 'Welcome' }, { state: 'visible' });
await tools.scroll({ deltaY: 800 });
await tools.pressKey('Escape');

const diag = tools.getDiagnostics(); // console/page errors + failed 4xx/5xx requests
```

Every action returns a structured `ActionResult` (`ok`, `action`, `details`, `durationMs`,
`error?`, `artifacts?`) and **does not throw** on action failure (so agents can decide
how to recover). `assert(...)` *does* throw, but attaches artifact paths to the error.

## Locator strategy (safe by default)

Prefer resilient, user-facing locators:

- `{ role: 'button', name: 'Sign in' }` (best)
- `{ label: 'Email' }`, `{ placeholder: 'Search' }`, `{ text: 'Welcome' }`
- `{ altText: 'Logo' }`, `{ title: 'Close' }`, `{ testId: 'status' }`

String DSL is also supported (useful for JSON repros / agent output):

- `role=button[name="Sign in"]`, `label=Email`, `text=Welcome`, `testid=status`
- `css=...` / `xpath=...` are accepted as **last-resort** fallbacks.

## Diagnostics & failure artifacts

`Diagnostics` attaches to a page and records:

- `consoleErrors`: `console.error` / console `assert` messages (with location).
- `pageErrors`: uncaught page exceptions (`pageerror`).
- `failedRequests`: HTTP responses with status **>= 400** and transport failures.

On action/assertion failure (when `captureOnFailure: true`), the tool captures:

- full-page screenshot (`.png`)
- DOM snapshot (`.html`)
- diagnostics summary (`.json`, includes URL/title + captured diagnostics)

## Deterministic repro replay

A repro is a JSON file describing ordered steps (see `repros/bug-report.example.json`).
Run it through the Playwright spec runner:

```powershell
# Replay the example repro (local fixture, deterministic)
npm run replay

# Replay a specific bug report
$env:REPRO_FILE="C:\path\to\bug-report.json"; npm run replay

# Watch the replay in demo mode
$env:REPRO_FILE="C:\path\to\bug-report.json"; npm run replay:demo
```

Notes:

- `navigate.url` can be absolute (`https://...`) or a local/relative path (resolved
  relative to the repro JSON file), which makes fixture-based repros deterministic.
- Set `"expectRepro": true` for a red-case repro that should fail an explicit
  `assert_text`, `assert_visible`, or `assert_url` step. Setup/action failures do
  not count as bug reproduction.

## Verifying the setup (smoke test)

The smoke test runs against a local HTML fixture (no internet required once browsers
are installed) and verifies actions, diagnostics capture, and failure artifacts:

```powershell
cd src/browser
npx playwright test tests/smoke.spec.ts
```
