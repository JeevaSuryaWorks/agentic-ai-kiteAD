# Autonomous QA & Exploratory Web Testing Agent (`agentic-ai-kiteAD`)

An industry-grade **Agentic AI** capstone project that autonomously explores web applications in a real headless browser (Playwright), hunts for functional and UI bugs using adversarial testing personas, verifies findings through deterministic script replay, and outputs **reproducible bug reports** alongside standalone **Playwright `.spec.ts` regression tests**.

Unlike brittle hand-written scripts or simple LLM wrappers, this project is engineered around four core pillars: **Agent Harness**, **Prompting**, **RAG**, and **Context Engineering**.

---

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

## License

Developed as an academic capstone project. See `LICENSE` if added.
