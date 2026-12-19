import json
import math
from pathlib import Path
from typing import Any


class DataError(ValueError):
    """Raised when an input file does not match the reporting schema."""


def load_json(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError) as error:
        raise DataError(f"Unable to read JSON from {path}: {error}") from error


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def require_object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DataError(f"{label} must be a JSON object")
    return value


def require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DataError(f"{label} must be a non-empty string")
    return value


def validate_trace(value: Any) -> dict[str, Any]:
    trace = require_object(value, "trace")
    if trace.get("schema_version") != 1:
        raise DataError("trace.schema_version must be 1")
    require_text(trace.get("scenario_id"), "trace.scenario_id")
    require_text(trace.get("title"), "trace.title")
    require_text(trace.get("plan"), "trace.plan")
    require_text(trace.get("output"), "trace.output")
    if not isinstance(trace.get("verified"), bool):
        raise DataError("trace.verified must be a boolean")
    steps = trace.get("steps")
    errors = trace.get("errors")
    if not isinstance(steps, list) or not steps:
        raise DataError("trace.steps must be a non-empty array")
    if not isinstance(errors, list):
        raise DataError("trace.errors must be an array")
    for index, value in enumerate(steps):
        step = require_object(value, f"trace.steps[{index}]")
        require_text(step.get("name"), f"trace.steps[{index}].name")
        require_text(step.get("expected"), f"trace.steps[{index}].expected")
        require_text(step.get("actual"), f"trace.steps[{index}].actual")
        if "dom" in step and not isinstance(step["dom"], str):
            raise DataError(f"trace.steps[{index}].dom must be a string")
        if "screenshot" in step:
            require_text(step["screenshot"], f"trace.steps[{index}].screenshot")
        action = require_object(step.get("action"), f"trace.steps[{index}].action")
        require_text(action.get("type"), f"trace.steps[{index}].action.type")
        if "assertion" in step:
            assertion = require_object(step["assertion"], f"trace.steps[{index}].assertion")
            if assertion.get("type") != "text":
                raise DataError(f"trace.steps[{index}].assertion.type must be 'text'")
            require_text(assertion.get("selector"), f"trace.steps[{index}].assertion.selector")
            require_text(assertion.get("expected"), f"trace.steps[{index}].assertion.expected")
    for index, value in enumerate(errors):
        error = require_object(value, f"trace.errors[{index}]")
        require_text(error.get("message"), f"trace.errors[{index}].message")
        if "type" in error:
            require_text(error["type"], f"trace.errors[{index}].type")
    return trace


def validate_dataset(value: Any) -> list[dict[str, Any]]:
    dataset = require_object(value, "dataset")
    scenarios = dataset.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise DataError("dataset.scenarios must be a non-empty array")
    seen: set[str] = set()
    for index, value in enumerate(scenarios):
        scenario = require_object(value, f"dataset.scenarios[{index}]")
        scenario_id = require_text(scenario.get("id"), f"dataset.scenarios[{index}].id")
        require_text(scenario.get("prompt"), f"dataset.scenarios[{index}].prompt")
        require_text(scenario.get("route"), f"dataset.scenarios[{index}].route")
        if scenario_id in seen:
            raise DataError(f"Duplicate scenario id: {scenario_id}")
        seen.add(scenario_id)
        if not isinstance(scenario.get("bug_present"), bool):
            raise DataError(f"dataset.scenarios[{index}].bug_present must be a boolean")
        if scenario["bug_present"]:
            require_text(scenario.get("expected_bug"), f"dataset.scenarios[{index}].expected_bug")
    if not any(scenario["bug_present"] for scenario in scenarios):
        raise DataError("dataset must contain at least one bug scenario")
    if all(scenario["bug_present"] for scenario in scenarios):
        raise DataError("dataset must contain at least one clean scenario")
    return scenarios


def validate_runs(value: Any, scenario_ids: set[str]) -> list[dict[str, Any]]:
    runs = value.get("runs") if isinstance(value, dict) else None
    if not isinstance(runs, list) or len(runs) < 2:
        raise DataError("runs file must contain at least two agent runs for comparison")
    names: set[str] = set()
    for run_index, value in enumerate(runs):
        run = require_object(value, f"runs[{run_index}]")
        name = require_text(run.get("agent"), f"runs[{run_index}].agent")
        if name in names:
            raise DataError(f"Duplicate agent name: {name}")
        names.add(name)
        results = run.get("results")
        if not isinstance(results, list):
            raise DataError(f"runs[{run_index}].results must be an array")
        if "metadata" in run and not isinstance(run["metadata"], dict):
            raise DataError(f"runs[{run_index}].metadata must be an object")
        actual_ids: set[str] = set()
        for result_index, value in enumerate(results):
            result = require_object(value, f"runs[{run_index}].results[{result_index}]")
            scenario_id = require_text(
                result.get("scenario_id"),
                f"runs[{run_index}].results[{result_index}].scenario_id",
            )
            if scenario_id in actual_ids:
                raise DataError(f"Duplicate result for {name}: {scenario_id}")
            if scenario_id not in scenario_ids:
                raise DataError(f"Unknown scenario id in {name}: {scenario_id}")
            actual_ids.add(scenario_id)
            if not isinstance(result.get("bug_detected"), bool):
                raise DataError(f"runs[{run_index}].results[{result_index}].bug_detected must be a boolean")
        if actual_ids != scenario_ids:
            missing = sorted(scenario_ids - actual_ids)
            raise DataError(f"{name} must have one result per scenario; missing: {', '.join(missing)}")
        for metric in ("avg_latency_ms", "input_tokens", "output_tokens", "token_cost_usd"):
            number = run.get(metric)
            if (
                isinstance(number, bool)
                or not isinstance(number, (int, float))
                or not math.isfinite(number)
                or number < 0
            ):
                raise DataError(f"runs[{run_index}].{metric} must be a non-negative number")
        for metric in ("input_tokens", "output_tokens"):
            if not isinstance(run[metric], int):
                raise DataError(f"runs[{run_index}].{metric} must be a non-negative integer")
    return runs
