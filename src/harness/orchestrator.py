"""Async Plan -> Act -> Observe -> Verify harness loop."""

import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, TypeVar

from src.harness.models import (
    ActionResult,
    AgentState,
    HarnessConfig,
    RunStatus,
    ToolCall,
    VerificationResult,
)
from src.harness.retry import LLMTimeoutError, PageLoadError, retry_async

T = TypeVar("T")


class Planner(Protocol):
    async def plan(self, state: AgentState) -> ToolCall: ...


class Actor(Protocol):
    async def act(self, call: ToolCall) -> ActionResult: ...


class Observer(Protocol):
    async def observe(self) -> dict[str, Any]: ...


class Verifier(Protocol):
    async def verify(
        self, state: AgentState, observation: dict[str, Any]
    ) -> VerificationResult: ...


class AgentOrchestrator:
    """Coordinates model and browser adapters without binding to a vendor SDK."""

    def __init__(
        self,
        *,
        planner: Planner,
        actor: Actor,
        observer: Observer,
        verifier: Verifier,
        config: HarnessConfig | None = None,
        reset_state: Callable[[], Awaitable[None]] | None = None,
        on_progress: Callable[[AgentState], None] | None = None,
    ) -> None:
        self.planner = planner
        self.actor = actor
        self.observer = observer
        self.verifier = verifier
        self.config = config or HarnessConfig()
        self.reset_state = reset_state
        self.on_progress = on_progress

    async def run(self, goal: str, current_url: str | None = None) -> AgentState:
        """Run until verified completion or a configured safety budget is reached."""
        state = AgentState(goal=goal, current_url=current_url)
        if self.reset_state is not None:
            await self.reset_state()
        state.last_observation = await self._retry(
            self.observer.observe,
            retry_on=(PageLoadError,),
            max_attempts=self.config.page_load_max_attempts,
        )
        state.current_url = state.last_observation.get("url", state.current_url)
        self._notify_progress(state)

        seen_actions: set[str] = set()
        while state.status == RunStatus.RUNNING:
            if state.steps_taken >= self.config.max_steps:
                self._stop(state, RunStatus.STEP_BUDGET_EXHAUSTED, "step budget exhausted")
                break
            if self._budget_status(state) is not None:
                self._stop_for_budget(state)
                break

            call = await self._retry(
                lambda: self.planner.plan(state),
                retry_on=(LLMTimeoutError,),
                max_attempts=self.config.llm_max_attempts,
            )
            state.tokens_used += call.tokens_used
            state.cost_usd += call.cost_usd
            self._notify_progress(state)
            if self._budget_status(state) is not None:
                self._stop_for_budget(state)
                break

            fingerprint = self._fingerprint(call)
            if fingerprint in seen_actions:
                self._stop(state, RunStatus.LOOP_DETECTED, "repeated identical action")
                break
            seen_actions.add(fingerprint)

            if call.name == "navigate":
                result = await self._retry(
                    lambda: self.actor.act(call),
                    retry_on=(PageLoadError,),
                    max_attempts=self.config.page_load_max_attempts,
                )
            else:
                result = await self.actor.act(call)
            state.steps_taken += 1
            state.action_history.append(call)
            state.action_results.append(result)
            state.tokens_used += result.tokens_used
            state.cost_usd += result.cost_usd

            observation = await self._retry(
                self.observer.observe,
                retry_on=(PageLoadError,),
                max_attempts=self.config.page_load_max_attempts,
            )
            state.last_observation = observation
            state.current_url = observation.get("url", state.current_url)
            trace_step = {
                "action": {
                    "name": call.name,
                    "arguments": call.arguments,
                },
                "expected_result": call.expected_result or "The action should advance the stated QA goal.",
                "actual_result": self._actual_result(result, observation),
                "dom_snapshot": json.dumps(observation, ensure_ascii=True),
            }
            screenshot = result.output.get("screenshot") if isinstance(result.output, dict) else None
            if isinstance(screenshot, str):
                trace_step["screenshot_reference"] = screenshot
            state.trace_steps.append(trace_step)
            if result.error:
                state.errors.append(result.error)
            for event in observation.get("browser_events", []):
                if isinstance(event, dict) and event.get("type") in {"http_error", "page_error", "console_error"}:
                    state.errors.append(json.dumps(event, ensure_ascii=True))
            self._notify_progress(state)
            if self._budget_status(state) is not None:
                trace_step["assertion"] = "Verification was not run because a configured budget was reached."
                self._stop_for_budget(state)
                break

            verification = await self._retry(
                lambda: self.verifier.verify(state, observation),
                retry_on=(LLMTimeoutError,),
                max_attempts=self.config.llm_max_attempts,
            )
            state.tokens_used += verification.tokens_used
            state.cost_usd += verification.cost_usd
            trace_step["assertion"] = verification.reason
            self._notify_progress(state)
            if self._budget_status(state) is not None:
                self._stop_for_budget(state)
                break
            if verification.complete:
                state.status = RunStatus.COMPLETED
                state.bug_report = verification.bug_report
                state.replay_assertions = verification.replay_assertions
                break

        state.final_output = {
            "status": state.status.value,
            "stop_reason": state.stop_reason,
            "bug_report": state.bug_report.model_dump(mode="json") if state.bug_report else None,
            "duplicate_bug_match": state.duplicate_bug_match,
        }
        self._notify_progress(state)
        return state

    def _notify_progress(self, state: AgentState) -> None:
        if self.on_progress is not None:
            self.on_progress(state)

    async def _retry(
        self,
        operation: Callable[[], Awaitable[T]],
        *,
        retry_on: tuple[type[Exception], ...],
        max_attempts: int,
    ) -> T:
        return await retry_async(
            operation,
            retry_on=retry_on,
            max_attempts=max_attempts,
            initial_delay_seconds=self.config.retry_initial_delay_seconds,
            max_delay_seconds=self.config.retry_max_delay_seconds,
            multiplier=self.config.retry_multiplier,
        )

    def _budget_status(self, state: AgentState) -> RunStatus | None:
        if state.tokens_used >= self.config.max_tokens:
            return RunStatus.TOKEN_BUDGET_EXHAUSTED
        if state.cost_usd >= self.config.max_cost_usd:
            return RunStatus.COST_BUDGET_EXHAUSTED
        return None

    def _stop_for_budget(self, state: AgentState) -> None:
        status = self._budget_status(state)
        if status is not None:
            self._stop(state, status, status.value.replace("_", " "))

    @staticmethod
    def _stop(state: AgentState, status: RunStatus, reason: str) -> None:
        state.status = status
        state.stop_reason = reason

    @staticmethod
    def _fingerprint(call: ToolCall) -> str:
        return json.dumps(
            {"name": call.name, "arguments": call.arguments},
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    @staticmethod
    def _actual_result(result: ActionResult, observation: dict[str, Any]) -> str:
        if result.error:
            return result.error
        summary = (
            json.dumps(result.output, ensure_ascii=True)
            if isinstance(result.output, dict)
            else str(result.output or "Action executed.")
        )
        page_title = observation.get("title")
        page_url = observation.get("url")
        details = [str(summary)]
        if page_title:
            details.append(f"title={page_title}")
        if page_url:
            details.append(f"url={page_url}")
        return "; ".join(details)
