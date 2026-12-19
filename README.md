# agentic-ai-kiteAD


## Hyper-Local Disaster & Flood Rescue Coordination Agent

## Autonomous QA & Exploratory Web Testing Agent (Browser Automation)

### Reporting & Evals

`src/reporting/` contains a dependency-free toolkit for converting browser-agent traces into bug reports, exporting verified traces as Playwright tests, inspecting traces in a local viewer, and comparing agent evaluation runs.

#### Bug reports

Input traces use schema version 1 and must come from a real captured agent run. A trace contains a scenario ID, title, verification status, plan, ordered steps (action, expected result, actual result, optional DOM snapshot, assertion, and screenshot reference), errors, and final output. No example or fabricated trace is bundled.

```powershell
python -m src.reporting report path\to\captured-trace.json --out-dir reports
```

This writes a Markdown report and machine-readable JSON report. Relative screenshot paths are embedded in the Markdown; keep them relative to the generated report, or use `data:image/...` URIs for inline viewing.

#### Verified trace to Playwright

Only traces with `"verified": true` are exported. Supported actions are `navigate`, `click`, `fill`, `check`, `uncheck`, `select_option`, `press`, `expect_text`, and `screenshot`.

```powershell
python -m src.reporting export-playwright path\to\captured-trace.json --out generated\captured-flow.spec.ts --base-url https://your-staging.example
npx playwright test generated\captured-flow.spec.ts
```

The exporter requires a real staging base URL via `--base-url` or `DEMO_STAGING_BASE_URL` when a trace uses relative URLs. The generated spec reads `DEMO_STAGING_BASE_URL` when set, falling back to the `--base-url` value. There is no localhost/demo default.

#### Live trace viewer

```powershell
python -m src.reporting serve-viewer
```

Open `http://127.0.0.1:8000/src/reporting/viewer/` and select a real schema-v1 trace JSON file. Nothing is preloaded. It groups plan, actions, expected/actual DOM evidence, errors, and output. Image data URIs render inline; other screenshot paths are shown as references.

#### Evaluation dataset and comparison

Create a dataset from verified scenarios on your app. The JSON root is an object containing a `scenarios` array; each entry has a unique `id`, `route`, `prompt`, boolean `bug_present`, and non-empty `expected_bug` when `bug_present` is true. Include both buggy and clean cases. There is deliberately no built-in dataset, because app-specific scenarios must be supplied and verified by your team.

Record at least two actual agent runs in a JSON object with a `runs` array. Each run includes a unique `agent` name, measured average `avg_latency_ms`, integer `input_tokens` and `output_tokens`, measured `token_cost_usd`, and one `results` entry per dataset scenario. Each result contains the matching `scenario_id` and the agent's boolean `bug_detected` prediction. An optional `metadata` object can retain real run IDs, agent versions, environment details, and trace locations. Missing/duplicate cases, unknown scenario IDs, non-finite numbers, and incomplete metrics are rejected rather than filled in.

```powershell
python -m src.reporting evaluate --dataset path\to\verified-dataset.json --runs path\to\recorded-agent-runs.json --out-dir reports\evaluation
```

Outputs are `comparison.json`, `comparison.md`, and a standalone `comparison.svg`. Detection rate is true positives divided by bug-present scenarios; false-positive rate is false positives divided by clean scenarios. Latency and token cost are reported from each run's measured aggregates, not estimated by the evaluator.

This repository provides reporting and scoring only; it does not include or connect to a demo/staging application, browser-agent runtime, or token billing provider. Capture traces and actual run metrics from your own app/agents, then pass those files to the CLI. No production results are generated until you provide real input files.

Run the focused tests with:

```powershell
python -m unittest discover -s tests -v
```

## Cost-of-change estimator Before it codes, the agent predicts effort, risk and which files will be touched. After the task, it compares the prediction with reality and improves. Over time you get a trustworthy "how long will this take?" engine.

### An agent that watches a long-running agent's context window and flags when it is getting polluted: contradictions, stale facts, irrelevant tool output. It then rewrites or prunes the context and proves the answers improved.
