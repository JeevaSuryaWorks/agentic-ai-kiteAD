"""Strict, honest comparison of measured agent evaluations."""

import json
import math
from pathlib import Path
from typing import Any


class EvaluationValidationError(ValueError):
    """Raised when an evaluation dataset or run record is incomplete."""


def load_json(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, UnicodeError, ValueError) as exc:
        raise EvaluationValidationError(f"Could not read valid JSON: {path}") from exc


def compare_evaluations(
    dataset: dict[str, Any],
    runs: dict[str, Any],
) -> dict[str, Any]:
    scenarios = _validate_dataset(dataset)
    validated_runs = _validate_runs(runs, scenarios)
    bug_scenarios = sum(1 for item in scenarios.values() if item["bug_present"])
    clean_scenarios = len(scenarios) - bug_scenarios
    results: list[dict[str, Any]] = []
    for run in validated_runs:
        true_positive = sum(
            1
            for result in run["results"]
            if scenarios[result["scenario_id"]]["bug_present"] and result["bug_detected"]
        )
        false_positive = sum(
            1
            for result in run["results"]
            if not scenarios[result["scenario_id"]]["bug_present"] and result["bug_detected"]
        )
        false_negative = bug_scenarios - true_positive
        true_negative = clean_scenarios - false_positive
        results.append(
            {
                "agent": run["agent"],
                "detection_rate": _ratio(true_positive, bug_scenarios),
                "false_positive_rate": _ratio(false_positive, clean_scenarios),
                "true_positive": true_positive,
                "false_positive": false_positive,
                "true_negative": true_negative,
                "false_negative": false_negative,
                "avg_latency_ms": run["avg_latency_ms"],
                "input_tokens": run["input_tokens"],
                "output_tokens": run["output_tokens"],
                "token_cost_usd": run["token_cost_usd"],
                "metadata": run.get("metadata", {}),
            }
        )
    return {
        "schema_version": 1,
        "scenario_count": len(scenarios),
        "bug_scenario_count": bug_scenarios,
        "clean_scenario_count": clean_scenarios,
        "agents": results,
    }


def write_comparison(
    dataset_path: str | Path,
    runs_path: str | Path,
    out_dir: str | Path,
) -> tuple[Path, Path, Path]:
    comparison = compare_evaluations(load_json(dataset_path), load_json(runs_path))
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    json_path = output / "comparison.json"
    markdown_path = output / "comparison.md"
    svg_path = output / "comparison.svg"
    json_path.write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(render_markdown(comparison), encoding="utf-8")
    svg_path.write_text(render_svg(comparison), encoding="utf-8")
    return json_path, markdown_path, svg_path


def render_markdown(comparison: dict[str, Any]) -> str:
    lines = [
        "# Agent evaluation comparison",
        "",
        f"- Scenarios: {comparison['scenario_count']}",
        f"- Bug-present: {comparison['bug_scenario_count']}",
        f"- Clean: {comparison['clean_scenario_count']}",
        "",
        "| Agent | Detection rate | False-positive rate | Avg latency (ms) | Input tokens | Output tokens | Token cost (USD) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for agent in comparison["agents"]:
        lines.append(
            f"| {_escape_md(agent['agent'])} | {_percentage(agent['detection_rate'])} | "
            f"{_percentage(agent['false_positive_rate'])} | {agent['avg_latency_ms']:.2f} | "
            f"{agent['input_tokens']} | {agent['output_tokens']} | {agent['token_cost_usd']:.8f} |"
        )
    lines.append("")
    return "\n".join(lines)


def render_svg(comparison: dict[str, Any]) -> str:
    width = 720
    row_height = 72
    height = 100 + row_height * len(comparison["agents"])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="24" y="34" font-family="sans-serif" font-size="20" font-weight="bold">Agent evaluation</text>',
        '<text x="24" y="62" font-family="sans-serif" font-size="12" fill="#555">Detection and false-positive rates from measured runs</text>',
    ]
    for index, agent in enumerate(comparison["agents"]):
        y = 90 + index * row_height
        detection = agent["detection_rate"]
        false_positive = agent["false_positive_rate"]
        parts.extend(
            [
                f'<text x="24" y="{y + 16}" font-family="sans-serif" font-size="13">{_xml(agent["agent"])}</text>',
                f'<rect x="24" y="{y + 24}" width="{detection * 420:.2f}" height="12" fill="#18864b"/>',
                f'<text x="454" y="{y + 34}" font-family="sans-serif" font-size="11">Detection {_percentage(detection)}</text>',
                f'<rect x="24" y="{y + 44}" width="{false_positive * 420:.2f}" height="12" fill="#c23b3b"/>',
                f'<text x="454" y="{y + 54}" font-family="sans-serif" font-size="11">False positives {_percentage(false_positive)}</text>',
            ]
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def _validate_dataset(dataset: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(dataset, dict) or not isinstance(dataset.get("scenarios"), list):
        raise EvaluationValidationError("Dataset must be an object containing a scenarios array.")
    scenarios: dict[str, dict[str, Any]] = {}
    for index, scenario in enumerate(dataset["scenarios"]):
        if not isinstance(scenario, dict):
            raise EvaluationValidationError(f"scenarios[{index}] must be an object.")
        scenario_id = scenario.get("id")
        if not isinstance(scenario_id, str) or not scenario_id.strip() or scenario_id in scenarios:
            raise EvaluationValidationError(f"scenarios[{index}].id must be unique and non-empty.")
        if not isinstance(scenario.get("route"), str) or not scenario["route"].strip():
            raise EvaluationValidationError(f"Scenario {scenario_id} requires a route.")
        if not isinstance(scenario.get("prompt"), str) or not scenario["prompt"].strip():
            raise EvaluationValidationError(f"Scenario {scenario_id} requires a prompt.")
        if type(scenario.get("bug_present")) is not bool:
            raise EvaluationValidationError(f"Scenario {scenario_id}.bug_present must be boolean.")
        if scenario["bug_present"] and (
            not isinstance(scenario.get("expected_bug"), str) or not scenario["expected_bug"].strip()
        ):
            raise EvaluationValidationError(f"Bug scenario {scenario_id} requires expected_bug.")
        scenarios[scenario_id] = scenario
    if not scenarios or not any(item["bug_present"] for item in scenarios.values()):
        raise EvaluationValidationError("Dataset must contain at least one bug-present scenario.")
    if all(item["bug_present"] for item in scenarios.values()):
        raise EvaluationValidationError("Dataset must contain both buggy and clean scenarios.")
    return scenarios


def _validate_runs(runs: Any, scenarios: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(runs, dict) or not isinstance(runs.get("runs"), list) or len(runs["runs"]) < 2:
        raise EvaluationValidationError("Runs must contain at least two measured agent runs.")
    names: set[str] = set()
    validated: list[dict[str, Any]] = []
    for index, run in enumerate(runs["runs"]):
        if not isinstance(run, dict):
            raise EvaluationValidationError(f"runs[{index}] must be an object.")
        name = run.get("agent")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise EvaluationValidationError(f"runs[{index}].agent must be unique and non-empty.")
        names.add(name)
        avg_latency = _finite_number(run.get("avg_latency_ms"), f"{name}.avg_latency_ms")
        cost = _finite_number(run.get("token_cost_usd"), f"{name}.token_cost_usd")
        if avg_latency < 0 or cost < 0:
            raise EvaluationValidationError(f"Run {name} has a negative latency or cost.")
        input_tokens = _integer(run.get("input_tokens"), f"{name}.input_tokens")
        output_tokens = _integer(run.get("output_tokens"), f"{name}.output_tokens")
        results = run.get("results")
        if not isinstance(results, list):
            raise EvaluationValidationError(f"Run {name}.results must be an array.")
        by_scenario: dict[str, dict[str, Any]] = {}
        for result in results:
            if not isinstance(result, dict):
                raise EvaluationValidationError(f"Run {name} contains a non-object result.")
            scenario_id = result.get("scenario_id")
            if scenario_id not in scenarios or scenario_id in by_scenario:
                raise EvaluationValidationError(f"Run {name} has an unknown or duplicate scenario result.")
            if type(result.get("bug_detected")) is not bool:
                raise EvaluationValidationError(f"Run {name} bug_detected values must be boolean.")
            by_scenario[scenario_id] = result
        if set(by_scenario) != set(scenarios):
            raise EvaluationValidationError(f"Run {name} must have exactly one result per dataset scenario.")
        validated.append(
            {
                **run,
                "agent": name,
                "avg_latency_ms": avg_latency,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "token_cost_usd": cost,
                "results": list(by_scenario.values()),
            }
        )
    return validated


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise EvaluationValidationError(f"{field} must be a finite number.")
    return float(value)


def _integer(value: Any, field: str) -> int:
    if type(value) is not int or value < 0:
        raise EvaluationValidationError(f"{field} must be a non-negative integer.")
    return value


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON value is not permitted: {value}")


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _percentage(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.1%}"


def _escape_md(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _xml(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )
