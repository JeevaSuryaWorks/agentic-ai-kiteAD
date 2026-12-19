# Autonomous QA & Exploratory Web Testing Agent (`agentic-ai-kiteAD`)

An industry-grade **Agentic AI** capstone project that autonomously explores web applications in a real headless browser (Playwright), hunts for functional and UI bugs using adversarial testing personas, verifies findings through deterministic script replay, and outputs **reproducible bug reports** alongside standalone **Playwright `.spec.ts` regression tests**.

Unlike brittle hand-written scripts or simple LLM wrappers, this project is engineered around four core pillars: **Agent Harness**, **Prompting**, **RAG**, and **Context Engineering**.

## Reporting & Evals

`src/reporting/` contains a dependency-free toolkit for converting browser-agent traces into bug reports, exporting verified traces as Playwright tests, inspecting traces in a local viewer, and comparing agent evaluation runs.

### Bug reports

Input traces use schema version 1 and must come from a real captured agent run. A trace contains a scenario ID, title, verification status, plan, ordered steps (action, expected result, actual result, optional DOM snapshot, assertion, and screenshot reference), errors, and final output. No example or fabricated trace is bundled.

```powershell
python -m src.reporting report path\to\captured-trace.json --out-dir reports
```

This writes a Markdown report and machine-readable JSON report. Relative screenshot paths are embedded in the Markdown; keep them relative to the generated report, or use `data:image/...` URIs for inline viewing.

### Verified trace to Playwright

Only traces with `"verified": true` are exported. Supported actions are `navigate`, `click`, `fill`, `check`, `uncheck`, `select_option`, `press`, `expect_text`, and `screenshot`.

```powershell
python -m src.reporting export-playwright path\to\captured-trace.json --out generated\captured-flow.spec.ts --base-url https://your-staging.example
npx playwright test generated\captured-flow.spec.ts
```

The exporter requires a real staging base URL via `--base-url` or `DEMO_STAGING_BASE_URL` when a trace uses relative URLs. The generated spec reads `DEMO_STAGING_BASE_URL` when set, falling back to the `--base-url` value. There is no localhost/demo default.

### Live trace viewer

```powershell
python -m src.reporting serve-viewer
```

Open `http://127.0.0.1:8000/src/reporting/viewer/` and select a real schema-v1 trace JSON file. Nothing is preloaded. It groups plan, actions, expected/actual DOM evidence, errors, and output. Image data URIs render inline; other screenshot paths are shown as references.

### Evaluation dataset and comparison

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

## Core Architecture

```mermaid
flowchart TD
    A[User Story / PRD + Staging URL] --> B[RAG Retriever<br/>PRDs, User Stories & Past Bugs]
    B --> C[Agent Harness Orchestrator<br/>Plan -> Act -> Observe -> Verify]
    C --> D[Browser Tool Layer<br/>Playwright Headless/Headed]
    D --> E[Telemetry & Capture<br/>DOM, Screenshots, Console & 4xx/5xx Errors]
    E --> F[Context Engineering<br/>DOM Pruning, Accessibility Tree & Memory]
    F --> C
    C --> G{Potential Bug Found?}
    G -- Yes --> H[Duplicate Check via RAG]
    H --> I[Deterministic .spec.ts Replay Runner]
    I -- Confirmed --> J[Bug Report + Screenshot + .spec.ts Script]
    G -- No --> C
```

### The 4 Engineering Pillars

1. **Agent Harness (`src/harness/`)**
   * `Plan → Act → Observe → Verify` orchestrator loop with strict step budgets.
   * Loop detection to halt repeated identical actions and prevent runaway token spend.
   * Retry/backoff handling for flaky page loads and LLM API timeouts.
   * Automated state-reset hooks (clearing cookies, `localStorage`, and session state) between runs.
2. **Browser Automation (`src/browser/`)**
   * Sandboxed Playwright wrapper supporting both headless CI mode and headed live-demo mode.
   * Safe locator helper prioritizing ARIA roles and visible text over brittle CSS selectors.
   * Real-time capture of console errors, uncaught page exceptions, failed network requests (`4xx`/`5xx`), and failure screenshots.
   * Deterministic `.spec.ts` replay runner to prove a reported bug actually reproduces.
3. **Context Engineering (`src/context/`)**
   * HTML/DOM sanitizer that strips `<script>`, `<style>`, SVGs, and hidden nodes.
   * Compact accessibility-tree and interactive element map with unique element IDs.
   * Token-budget manager with dynamic truncation and rolling action-history compression (last `N` full steps + summary of older steps).
4. **RAG & Prompting (`src/rag/`, `src/prompts/`)**
   * Vector store (Chroma/FAISS) indexing product PRDs, user stories, design-system rules, and historical bug reports with metadata filtering (`feature`, `page_url`, `severity`, `status`).
   * Duplicate-bug detector queried before filing any new issue.
   * Role-separated system prompts for **Planner**, **Explorer**, and **Verifier** agents.
   * Adversarial testing personas (empty submits, boundary values, double-clicks, invalid formats) with strict JSON output schemas and zero-hallucination grounding rules.

### Current Harness Implementation

The async harness coordinates a planner, browser action adapter, observer, and verifier in a bounded **Plan -> Act -> Observe -> Verify** loop. LLM adapters should raise `LLMTimeoutError` for retryable request timeouts; browser adapters should raise `PageLoadError` for transient page-load failures. The harness applies bounded exponential backoff only to these declared transient errors, while other exceptions propagate.

The orchestrator enforces step, token, and estimated-cost budgets and stops before executing a repeated identical action. Pass `reset_browser_state` as its `reset_state` callback to clear browser-context cookies and local/session storage for currently open pages before each run. Storage is origin-scoped, so open a page for each origin whose storage must be cleared.

The browser, context, RAG, prompt, reporting, and evaluation packages are initialized for subsequent implementation.

---

## Project Structure

```text
agentic-ai-kiteAD/
├── src/
│   ├── harness/        # Member 1: Core orchestrator, state machine, budgets, retries
│   ├── browser/        # Member 2: Playwright wrapper, actions, error & screenshot capture
│   ├── context/        # Member 3: DOM pruning, accessibility tree, token budgeting, memory
│   ├── rag/            # Member 4: Vector DB, chunking, metadata filtering, duplicate check
│   ├── prompts/        # Member 4: Planner, Explorer, Verifier & adversarial persona prompts
│   └── reporting/      # Member 5: Bug report exporter, .spec.ts generator, trace viewer UI
├── evals/              # Member 5: Golden eval dataset & Naive vs. Harness benchmark scripts
├── demo_app/           # Target staging web app with intentional seeded bugs for demos
├── reports/            # Generated Markdown/JSON bug reports, screenshots & .spec.ts files
├── requirements.txt
├── .env.example
└── README.md
```

---

## Team Ownership & Branches

| Member | Branch | Primary Folder(s) | Key Deliverables |
| :--- | :--- | :--- | :--- |
| **Member 1 (Lead)** | `feat/agent-harness` | `src/harness/` | Core loop, shared Pydantic/JSON schemas, loop/cost caps, retries, state resets |
| **Member 2** | `feat/browser-automation` | `src/browser/` | Playwright actions, ARIA locator helper, error/screenshot capture, replay runner |
| **Member 3** | `feat/context-dom-pruning` | `src/context/` | DOM sanitizer, accessibility tree map, token counter, rolling action memory |
| **Member 4** | `feat/rag-prompts` | `src/rag/`, `src/prompts/` | PRD/bug vector store, duplicate detector, role & adversarial JSON prompts |
| **Member 5** | `feat/reporting-evals` | `src/reporting/`, `evals/` | Bug report & `.spec.ts` exporters, live Trace Viewer UI, golden eval suite |

---

## Quick Start

### 1. Prerequisites

* Python 3.10+
* Node.js 18+ (for Playwright `.spec.ts` script replay)
* Git
* An LLM API key (configured via `.env`)

### 2. Clone & Install

```bash
git clone https://github.com/JeevaSuryaWorks/agentic-ai-kiteAD.git
cd agentic-ai-kiteAD

# Create and activate virtual environment
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows:
# .venv\Scripts\activate

# Install Python dependencies & Playwright browsers
pip install -r requirements.txt
playwright install chromium
```

### 3. Configure Environment

Copy `.env.example` to `.env` and fill in your values:

```env
LLM_API_KEY=your_api_key_here
LLM_MODEL=your_model_name
TARGET_APP_URL=http://localhost:3000
MAX_STEPS=25
HEADLESS=true
```

### 4. Run the Agent

```bash
# Run an exploratory test session against the target staging app
python -m src.harness.runner --url http://localhost:3000 --story "Test user signup and checkout flows"

# Launch the Trace Viewer UI
streamlit run src/reporting/trace_viewer.py

# Run the automated evaluation benchmark
python -m evals.run_evals
```

## Development

Python 3.10+ and Pydantic 2 are required. Run the harness tests with:

```bash
python -m unittest discover -s tests
```

---

## Sample Output

### Reproducible Bug Report (`reports/BUG-001.md`)

```markdown
## [BUG-001] Checkout submits with empty required phone field (HTTP 500)
- **Severity:** High
- **Page URL:** `http://localhost:3000/checkout`
- **Persona:** Adversarial Form Tester (Empty/Boundary Inputs)
- **Status:** Verified via deterministic Playwright replay
- **Duplicate Check:** No matching historical bug found (max cosine similarity: 0.31)

### Steps to Reproduce
1. Navigate to `/checkout` with 1 item in cart.
2. Leave the **Phone Number** field blank.
3. Click the **Place Order** button.

### Expected vs. Actual
- **Expected:** Inline validation error prevents form submission.
- **Actual:** Form submits to `POST /api/orders` and returns `500 Internal Server Error`.

### Evidence
- **Network Error:** `POST /api/orders -> 500`
- **Screenshot:** `reports/screenshots/bug-001.png`
- **Regression Script:** `reports/tests/bug-001.spec.ts`
```

---

## Evaluation Benchmarks

We compare a **Naive Raw-HTML Agent** (no DOM pruning, no harness caps, no RAG) against our **Full Agent (`agentic-ai-kiteAD`)** across 20–30 seeded test scenarios:

| Metric | Naive Raw-HTML Agent | Our Harness + RAG + Pruned DOM |
| :--- | :--- | :--- |
| **Bug Detection Rate** | *TBD (populate from `evals/`)* | *TBD* |
| **False Positive Rate** | *TBD* | *TBD* |
| **Avg. Tokens / Step** | *TBD* | *TBD* |
| **Avg. Latency / Run** | *TBD* | *TBD* |
| **Loop / Crash Incidents** | *TBD* | *TBD* |

---

## Git Workflow

Keep all changes inside your assigned directory to avoid merge conflicts.

```bash
# Daily sync with main before starting work
git checkout main
git pull origin main
git checkout <your-branch-name>
git merge main

# Commit and push updates
git add .
git commit -m "feat: concise description of changes"
git push
```

Open a Pull Request on GitHub to merge your feature branch into `main`—do not push directly to `main`.

---

## Additional Project Concepts

The earlier project concept was a Hyper-Local Disaster & Flood Rescue Coordination Agent.

### Cost-of-change estimator

Before it codes, the agent predicts effort, risk and which files will be touched. After the task, it compares the prediction with reality and improves. Over time you get a trustworthy "how long will this take?" engine.

### Context monitoring agent

An agent that watches a long-running agent's context window and flags when it is getting polluted: contradictions, stale facts, irrelevant tool output. It then rewrites or prunes the context and proves the answers improved.

## License

Developed as an academic capstone project. See `LICENSE` if added.
