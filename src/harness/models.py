"""Pydantic models shared by the harness components."""

from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STEP_BUDGET_EXHAUSTED = "step_budget_exhausted"
    TOKEN_BUDGET_EXHAUSTED = "token_budget_exhausted"
    COST_BUDGET_EXHAUSTED = "cost_budget_exhausted"
    LOOP_DETECTED = "loop_detected"


class ToolCall(SchemaModel):
    """A normalized tool action proposed by the planner."""

    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    expected_result: str | None = None
    tokens_used: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class ActionResult(SchemaModel):
    """Outcome and usage for one executed tool action."""

    success: bool
    output: Any = None
    error: str | None = None
    tokens_used: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class BugReport(SchemaModel):
    """Structured, reproducible report for a verified defect."""

    title: str = Field(min_length=1)
    severity: str = Field(min_length=1)
    page_url: HttpUrl
    steps_to_reproduce: list[str] = Field(min_length=1)
    expected: str = Field(min_length=1)
    actual: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)


class ReplayAssertion(SchemaModel):
    """A deterministic Playwright assertion derived from observed behavior."""

    kind: Literal["text_visible", "text_absent", "url_contains"]
    value: str = Field(min_length=1, max_length=500)


class VerificationResult(SchemaModel):
    """Verifier's decision for the observed state."""

    complete: bool
    bug_report: BugReport | None = None
    reason: str | None = None
    replay_assertions: list[ReplayAssertion] = Field(default_factory=list)
    tokens_used: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class AgentState(SchemaModel):
    """Serializable state of one exploratory test run."""

    goal: str = Field(min_length=1)
    scenario_id: str = Field(default_factory=lambda: uuid4().hex)
    current_url: str | None = None
    status: RunStatus = RunStatus.RUNNING
    steps_taken: int = Field(default=0, ge=0)
    tokens_used: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    action_history: list[ToolCall] = Field(default_factory=list)
    action_results: list[ActionResult] = Field(default_factory=list)
    trace_steps: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    last_observation: dict[str, Any] = Field(default_factory=dict)
    bug_report: BugReport | None = None
    replay_assertions: list[ReplayAssertion] = Field(default_factory=list)
    duplicate_bug_match: dict[str, Any] | None = None
    stop_reason: str | None = None
    final_output: dict[str, Any] = Field(default_factory=dict)


class HarnessConfig(SchemaModel):
    """Run budgets and retry policies, expressed as plain JSON-compatible data."""

    max_steps: int = Field(default=25, ge=1)
    max_tokens: int = Field(default=50_000, ge=0)
    max_cost_usd: float = Field(default=5.0, ge=0, allow_inf_nan=False)
    llm_max_attempts: int = Field(default=3, ge=1)
    page_load_max_attempts: int = Field(default=3, ge=1)
    retry_initial_delay_seconds: float = Field(default=0.25, ge=0, allow_inf_nan=False)
    retry_max_delay_seconds: float = Field(default=2.0, ge=0, allow_inf_nan=False)
    retry_multiplier: float = Field(default=2.0, ge=1, allow_inf_nan=False)
