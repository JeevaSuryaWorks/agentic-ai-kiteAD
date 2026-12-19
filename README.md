# agentic-ai-kiteAD

An autonomous QA and exploratory web-testing agent. Its async harness coordinates a planner, browser action adapter, observer, and verifier in a bounded **Plan -> Act -> Observe -> Verify** loop.

## Project structure

```text
src/
  harness/     Shared Pydantic schemas, orchestration, retry, and reset hooks
  browser/     Browser automation adapters
  context/     DOM and agent-context utilities
  rag/         Retrieval-augmented generation components
  prompts/     Agent prompts and testing personas
  reporting/   Bug-report and replay-test output
evals/         Evaluation datasets and benchmarks
tests/         Harness tests
```

The browser, context, RAG, prompt, reporting, and evaluation packages are initialized for subsequent implementation.

## Harness safety controls

The orchestrator enforces step, token, and estimated-cost budgets and stops before executing a repeated identical action. LLM adapters should raise `LLMTimeoutError` for retryable request timeouts; browser adapters should raise `PageLoadError` for transient page-load failures. The harness applies bounded exponential backoff only to these declared transient errors. Other exceptions propagate.

Pass `reset_browser_state` as the orchestrator's `reset_state` callback to clear browser-context cookies and local/session storage for currently open pages before each run. Storage is origin-scoped, so open a page for each origin whose storage must be cleared.

## Development

Python 3.10+ and Pydantic 2 are required.

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests
```
