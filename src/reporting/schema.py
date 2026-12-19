"""Strict schema-v1 validation for captured agent traces."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.harness.models import AgentState

MAX_TRACE_BYTES = 10 * 1024 * 1024
_TRACE_KEYS = {
    "schema_version",
    "scenario_id",
    "title",
    "verified",
    "plan",
    "steps",
    "errors",
    "final_output",
}


class TraceValidationError(ValueError):
    """Raised when a trace is missing required, correctly typed evidence."""


def load_trace(path: str | Path) -> dict[str, Any]:
    trace_path = Path(path)
    try:
        if trace_path.stat().st_size > MAX_TRACE_BYTES:
            raise TraceValidationError(f"Trace exceeds the {MAX_TRACE_BYTES}-byte size limit.")
        value = json.loads(trace_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TraceValidationError(f"Could not read valid JSON trace: {trace_path}") from exc
    return validate_trace(value)


def validate_trace(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TraceValidationError("Trace root must be a JSON object.")
    missing = _TRACE_KEYS - value.keys()
    if missing:
        raise TraceValidationError(f"Trace is missing required fields: {', '.join(sorted(missing))}.")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise TraceValidationError("Only integer schema_version 1 is supported.")
    for field in ("scenario_id", "title"):
        if not isinstance(value[field], str) or not value[field].strip():
            raise TraceValidationError(f"{field} must be a non-empty string.")
    if type(value["verified"]) is not bool:
        raise TraceValidationError("verified must be a boolean.")
    if not isinstance(value["steps"], list):
        raise TraceValidationError("steps must be an ordered array.")
    for index, step in enumerate(value["steps"]):
        _validate_step(step, index)
    assertions = value.get("replay_assertions", [])
    if not isinstance(assertions, list):
        raise TraceValidationError("replay_assertions must be an array.")
    for index, assertion in enumerate(assertions):
        if (
            not isinstance(assertion, dict)
            or assertion.get("kind") not in {"text_visible", "text_absent", "url_contains"}
            or not isinstance(assertion.get("value"), str)
            or not assertion["value"].strip()
        ):
            raise TraceValidationError(f"replay_assertions[{index}] is invalid.")
    if not isinstance(value["errors"], list):
        raise TraceValidationError("errors must be an array.")
    for index, error in enumerate(value["errors"]):
        if not isinstance(error, (str, dict)):
            raise TraceValidationError(f"errors[{index}] must be a string or object.")
    if not isinstance(value["plan"], (str, list, dict)):
        raise TraceValidationError("plan must be a string, array, or object.")
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TraceValidationError("Trace must contain only finite JSON-compatible values.") from exc
    return value


def trace_from_state(state: AgentState) -> dict[str, Any]:
    trace = {
        "schema_version": 1,
        "scenario_id": state.scenario_id,
        "title": state.goal,
        "verified": state.status.value == "completed",
        "plan": state.goal,
        "steps": state.trace_steps,
        "replay_assertions": [
            assertion.model_dump(mode="json") for assertion in state.replay_assertions
        ],
        "errors": state.errors,
        "final_output": state.final_output,
    }
    return validate_trace(trace)


def write_trace(state: AgentState, path: str | Path) -> Path:
    trace = trace_from_state(state)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(trace, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return destination


def _validate_step(step: Any, index: int) -> None:
    if not isinstance(step, dict):
        raise TraceValidationError(f"steps[{index}] must be an object.")
    for field in ("action", "expected_result", "actual_result"):
        if field not in step:
            raise TraceValidationError(f"steps[{index}] is missing {field}.")
    action = step["action"]
    if not (
        isinstance(action, str) and action.strip()
        or isinstance(action, dict) and action
    ):
        raise TraceValidationError(f"steps[{index}].action must be a non-empty string or object.")
    for field in ("expected_result", "actual_result"):
        if not isinstance(step[field], str):
            raise TraceValidationError(f"steps[{index}].{field} must be a string.")
    for field in ("dom_snapshot", "assertion", "screenshot_reference"):
        if field in step and not isinstance(step[field], str):
            raise TraceValidationError(f"steps[{index}].{field} must be a string when present.")
