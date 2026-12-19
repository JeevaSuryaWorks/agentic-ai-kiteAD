"""Command-line runner for a real browser and configured Gemini/Groq provider."""

import argparse
import asyncio
import json
import math
import os
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from src.browser.session import BrowserSession
from src.harness.models import AgentState, HarnessConfig
from src.harness.orchestrator import AgentOrchestrator
from src.harness.provider import LLMClient, LLMPlanner, LLMVerifier, ProviderSettings
from src.harness.state_reset import reset_browser_state
from src.rag.store import SQLiteRAGStore
from src.reporting.schema import write_trace


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run an autonomous QA session on an authorized web app.")
    parser.add_argument("--url", default=os.getenv("TARGET_APP_URL"), help="Target application URL.")
    parser.add_argument("--story", required=True, help="QA goal or user story.")
    parser.add_argument("--headless", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--max-steps", type=int, default=None)
    return parser


async def run_agent(
    args: argparse.Namespace,
    *,
    confirm_page_data_sharing: bool,
    confirm_mutating_actions: bool,
    on_progress: Callable[[AgentState], None] | None = None,
) -> tuple[AgentState, Path]:
    if not args.url:
        raise ValueError("Pass --url or configure TARGET_APP_URL.")
    parsed = urlsplit(args.url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Target URL must be an absolute HTTP(S) URL.")
    if not _env_bool("ALLOW_PAGE_DATA_TO_LLM", False) or not confirm_page_data_sharing:
        raise ValueError(
            "The server must enable ALLOW_PAGE_DATA_TO_LLM=true and the user must confirm page-data sharing."
        )

    settings = ProviderSettings.from_env()
    headless = _env_bool("HEADLESS", True) if args.headless is None else args.headless
    allowed_hosts = tuple(
        host.strip()
        for host in os.getenv("ALLOWED_HOSTS", "").split(",")
        if host.strip()
    )
    if not allowed_hosts:
        allowed_hosts = (parsed.hostname,)
    browser = BrowserSession(
        headless=headless,
        allowed_hosts=allowed_hosts,
        allow_mutating_actions=(
            _env_bool("ALLOW_MUTATING_ACTIONS", False) and confirm_mutating_actions
        ),
        executable_path=os.getenv("CHROMIUM_EXECUTABLE_PATH") or None,
    )
    client = LLMClient(settings)
    try:
        await browser.start()
        rag_store = SQLiteRAGStore(os.getenv("RAG_DB_PATH", "data/qa-context.sqlite3"))

        async def reset_and_open_target() -> None:
            if browser.context is None:
                raise RuntimeError("Browser context did not initialize.")
            await reset_browser_state(browser.context)
            await browser.navigate(args.url)

        config = HarnessConfig(
            max_steps=args.max_steps if args.max_steps is not None else _env_int("MAX_STEPS", 25),
            max_tokens=_env_int("MAX_TOKENS", 50_000),
            max_cost_usd=_env_float("MAX_COST_USD", 5.0),
        )
        orchestrator = AgentOrchestrator(
            planner=LLMPlanner(
                client,
                rag_store=rag_store,
                context_tokens=_env_int("CONTEXT_MAX_TOKENS", 5000),
            ),
            actor=browser,
            observer=browser,
            verifier=LLMVerifier(client, rag_store=rag_store),
            config=config,
            reset_state=reset_and_open_target,
            on_progress=on_progress,
        )
        state = await orchestrator.run(args.story, current_url=args.url)
        trace_path = write_trace(
            state,
            Path(os.getenv("TRACE_OUTPUT_DIR", "reports/traces")) / f"{state.scenario_id}.json",
        )
        return state, trace_path
    finally:
        try:
            await client.close()
        finally:
            await browser.close()


async def _run(args: argparse.Namespace) -> int:
    state, trace_path = await run_agent(
        args,
        confirm_page_data_sharing=_env_bool("ALLOW_PAGE_DATA_TO_LLM", False),
        confirm_mutating_actions=_env_bool("ALLOW_MUTATING_ACTIONS", False),
    )
    print(
        json.dumps(
            {"state": state.model_dump(mode="json"), "trace_path": str(trace_path)},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if state.status.value == "completed" else 2


def main() -> None:
    env_file = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(env_file, override=False)
    args = _build_parser().parse_args()
    try:
        exit_code = asyncio.run(_run(args))
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(f"Agent run failed: {exc}") from exc
    raise SystemExit(exit_code)


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false.")
    return normalized == "true"


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    if value < 1:
        raise ValueError(f"{name} must be positive.")
    return value


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be a non-negative number.") from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative number.")
    return value


if __name__ == "__main__":
    main()
