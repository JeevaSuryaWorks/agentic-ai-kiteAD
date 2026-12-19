# Autonomous QA & Exploratory Web Testing Agent

This repository contains a Python agent runtime that explores an authorized web
application in a real Playwright Chromium browser, asks a configured Gemini or
Groq model to plan and verify one action at a time, and saves evidence as a
validated trace. The reporting tools turn captured traces into reports, verified
traces with deterministic assertions into Playwright specs, and supplied
measurements into evaluation comparisons.

There is no bundled target application, sample trace, evaluation dataset, or
fabricated production result. The production runner uses real browser and LLM
adapters; unit tests use test doubles where isolation is useful, and the browser
integration tests exercise a real browser against a local fixture server.

## Architecture

```text
src/
  harness/       Plan -> Act -> Observe -> Verify, safety budgets, provider adapters
  browser/       Playwright session, element actions, browser telemetry, reset hook
  context/       DOM sanitization, observation budget, rolling action history
  rag/           Local SQLite FTS5 indexing, retrieval, duplicate matching
  prompts/       Planner, verifier, explorer, and adversarial-persona prompts
  dashboard/     Loopback-only Python HTTP API and server-served HTML/CSS/JS UI
  reporting/     Trace validation, Markdown/JSON reports, replay export, viewer, evals
evals/           Evaluation package namespace; datasets and measured runs are supplied by you
tests/           Unit tests and local real-browser integration tests
```

### Runtime

The asynchronous harness coordinates a planner, a Playwright action adapter, an
observer, and a verifier. It records actions and observations, stops on repeated
identical actions, and enforces step, token, and estimated-cost budgets. Retries
use bounded exponential backoff for declared transient page-load and LLM timeout
errors; other errors are surfaced. Token usage comes from provider responses.
Cost is calculated from the USD-per-million rates you configure, not fetched from
a billing API.

The browser observes visible text and interactive elements, sanitizes a bounded
DOM snapshot, and records console errors, uncaught page exceptions, failed
requests, and HTTP `4xx`/`5xx` responses. It blocks sensitive input types and
requires explicit opt-in before clicks or Enter presses that might submit a form.
The runner also requires explicit consent before sending page observations to an
LLM provider. Navigation is restricted to the target host unless you configure
`ALLOWED_HOSTS`.

The reset hook clears browser-context cookies and local/session storage for open
pages before a run. Storage remains origin-scoped; the runner opens the target
origin after reset.

### Context and retrieval

`src/context/` removes scripts, styles, SVG and hidden content from the DOM
snapshot and bounds the observation sent to the model. Token sizing is an
estimate, not the provider's tokenizer. The RAG store is **local SQLite FTS5
lexical retrieval**, not an embedding or vector database. It supports text
chunking, metadata filters, and lexical duplicate matching without sending
documents to a separate embedding service.

Index product requirements, user stories, or prior bug reports you are authorized
to use:

```powershell
python -m src.rag.cli index .\docs\requirements.md --id checkout-requirements --metadata '{"feature":"checkout"}'
python -m src.rag.cli search "required phone validation" --filter feature=checkout
```

The database defaults to `data/qa-context.sqlite3`.

## Setup

Requirements: Python 3.10+, Node.js 18+ for generated TypeScript replay specs,
and an API credential for one supported provider.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
Copy-Item .env.example src\.env
```

For generated `.spec.ts` files, install the Node development dependency and its
browser:

```powershell
npm install
npx playwright install chromium
```

Configure `src/.env` (or equivalent process environment variables). Set the
provider model and credential and the model's input/output USD-per-million rates.
Only one provider is required:

```env
LLM_PROVIDER=gemini
LLM_MODEL=your-supported-model
GEMINI_API=your-credential
LLM_INPUT_USD_PER_MILLION=your-input-rate
LLM_OUTPUT_USD_PER_MILLION=your-output-rate
TARGET_APP_URL=https://your-authorized-staging.example
ALLOW_PAGE_DATA_TO_LLM=false
ALLOW_MUTATING_ACTIONS=false
```

`.env` files are ignored by Git. Never commit credentials. Before a run, review
the target's authorization and data-handling requirements, then explicitly set
`ALLOW_PAGE_DATA_TO_LLM=true` to approve sending rendered observations to the
selected provider. Set `ALLOW_MUTATING_ACTIONS=true` only for an authorized,
disposable test target where form submission and other click actions are safe.
The target host is allowlisted by default; `ALLOWED_HOSTS` accepts a
comma-separated list of additional hosts when needed.

## Run the agent

```powershell
python -m src.harness.runner --url https://your-authorized-staging.example --story "Verify checkout validation for an empty phone number"
```

Launch the local control dashboard instead:

```powershell
python -m src.dashboard.server
```

Open `http://127.0.0.1:8000/`. It connects to the same runner, trace/report
exporters, SQLite RAG index, and measured evaluation tools. The dashboard binds
to loopback only; provider credentials remain in the server environment and are
never returned to the browser. Starting a run requires both the server's
`ALLOW_PAGE_DATA_TO_LLM=true` setting and an explicit per-run confirmation in the
UI.

Useful limits and paths can be configured through `MAX_STEPS`, `MAX_TOKENS`,
`MAX_COST_USD`, `LLM_TIMEOUT_SECONDS`, `CONTEXT_MAX_TOKENS`,
`TRACE_OUTPUT_DIR`, `RAG_DB_PATH`, and `CHROMIUM_EXECUTABLE_PATH`. A returned run
is written as a schema-v1 JSON trace under `reports/traces/`. The command exits
non-zero when the run does not complete successfully. Live provider runs are
not part of the test suite: they transmit page data and may incur charges.

## Reports and regression specs

Create a Markdown report and machine-readable JSON report from a captured trace:

```powershell
python -m src.reporting report .\reports\traces\<trace>.json --out-dir .\reports
```

Export a verified trace only when it contains a deterministic assertion. Relative
navigation requires a real staging base URL; there is no localhost/demo default.
Element IDs are resolved from the captured observation to accessible Playwright
locators.

```powershell
python -m src.reporting export-playwright .\reports\traces\<trace>.json --out .\generated\<trace>.spec.ts --base-url https://your-authorized-staging.example
npx playwright test .\generated\<trace>.spec.ts
```

`DEMO_STAGING_BASE_URL` can be used instead of `--base-url`. The generated spec
includes the recorded action sequence and the verifier's supported
`text_visible`, `text_absent`, or `url_contains` assertions. Review generated
tests before running them against a target.

Start the local-only trace viewer:

```powershell
python -m src.reporting serve-viewer
```

Open `http://127.0.0.1:8000/src/reporting/viewer/` and select a real trace file.
The viewer binds to loopback and does not preload, upload, or fabricate traces.

## Evaluation comparisons

Provide a dataset with both buggy and clean app-specific scenarios, and at least
two actual agent runs with complete per-scenario predictions and measured latency,
token counts, and token cost. The evaluator rejects missing, duplicate, unknown,
or non-finite data instead of filling in results.

```powershell
python -m src.reporting evaluate --dataset .\evals\verified-dataset.json --runs .\evals\measured-runs.json --out-dir .\reports\evaluation
```

It creates `comparison.json`, `comparison.md`, and `comparison.svg`. Detection
rate and false-positive rate use supplied labels and predictions; latency, token
counts, and cost are reported from measured run aggregates. No benchmark results
are bundled.

## Validation

Run the complete local suite:

```powershell
python -m unittest discover -v
```

The integration suite starts a local HTTP fixture and uses real Chromium. It
does not call Gemini, Groq, or any external target. The reporting package can
also be smoke-tested without a provider:

```powershell
python -m src.reporting --help
python -m src.harness.runner --help
python -m src.rag.cli --help
```
