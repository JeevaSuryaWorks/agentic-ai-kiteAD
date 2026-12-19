from html import escape
from typing import Any

from .schemas import validate_dataset, validate_runs


def evaluate(dataset_value: Any, runs_value: Any) -> dict[str, Any]:
    scenarios = validate_dataset(dataset_value)
    scenario_by_id = {scenario["id"]: scenario for scenario in scenarios}
    runs = validate_runs(runs_value, set(scenario_by_id))
    bug_count = sum(scenario["bug_present"] for scenario in scenarios)
    clean_count = len(scenarios) - bug_count
    agent_results: list[dict[str, Any]] = []
    for run in runs:
        outcomes = {result["scenario_id"]: result["bug_detected"] for result in run["results"]}
        true_positive = sum(
            scenario["bug_present"] and outcomes[scenario["id"]]
            for scenario in scenarios
        )
        false_positive = sum(
            not scenario["bug_present"] and outcomes[scenario["id"]]
            for scenario in scenarios
        )
        false_negative = bug_count - true_positive
        true_negative = clean_count - false_positive
        agent_results.append(
            {
                "agent": run["agent"],
                "evaluated_scenarios": len(scenarios),
                "detection_rate": true_positive / bug_count,
                "false_positive_rate": false_positive / clean_count,
                "avg_latency_ms": run["avg_latency_ms"],
                "total_tokens": run["input_tokens"] + run["output_tokens"],
                "input_tokens": run["input_tokens"],
                "output_tokens": run["output_tokens"],
                "token_cost_usd": run["token_cost_usd"],
                "metadata": run.get("metadata", {}),
                "confusion_matrix": {
                    "true_positive": true_positive,
                    "false_positive": false_positive,
                    "true_negative": true_negative,
                    "false_negative": false_negative,
                },
            }
        )
    return {
        "schema_version": 1,
        "dataset": dataset_value.get("name", "unnamed"),
        "scenario_count": len(scenarios),
        "bug_scenario_count": bug_count,
        "clean_scenario_count": clean_count,
        "agents": agent_results,
    }


def comparison_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Agent evaluation: {report['dataset']}",
        "",
        f"Scenarios: {report['scenario_count']} "
        f"({report['bug_scenario_count']} buggy, {report['clean_scenario_count']} clean).",
        "",
        "| Agent | Detection rate | False-positive rate | Avg latency (ms) | Total tokens | Token cost (USD) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for result in report["agents"]:
        lines.append(
            f"| {result['agent']} | {result['detection_rate']:.1%} "
            f"| {result['false_positive_rate']:.1%} | {result['avg_latency_ms']:.0f} "
            f"| {result['total_tokens']:,} | ${result['token_cost_usd']:.4f} |"
        )
    lines.extend(["", "Confusion counts and full-precision values are in `comparison.json`.", ""])
    return "\n".join(lines)


def comparison_svg(report: dict[str, Any]) -> str:
    agents = report["agents"]
    width = 920
    panel_width = width / len(agents)
    metrics = [
        ("Detection rate", "detection_rate", 1.0, "%"),
        ("False-positive rate", "false_positive_rate", 1.0, "%"),
        ("Average latency", "avg_latency_ms", max(1, max(a["avg_latency_ms"] for a in agents)), " ms"),
        ("Token cost", "token_cost_usd", max(0.0001, max(a["token_cost_usd"] for a in agents)), " USD"),
    ]
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 470" role="img" aria-labelledby="title description">',
        "<title id=\"title\">Agent evaluation comparison</title>",
        '<desc id="description">Comparison of detection, false positives, latency, and token cost.</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="24" y="34" font-family="Arial,sans-serif" font-size="21" font-weight="bold">Agent evaluation comparison</text>',
    ]
    for index, (title, key, scale, unit) in enumerate(metrics):
        y = 105 + index * 88
        lines.append(f'<text x="24" y="{y}" font-family="Arial,sans-serif" font-size="14" font-weight="bold">{escape(title)}</text>')
        for agent_index, agent in enumerate(agents):
            x = 26 + agent_index * panel_width
            name_y = y + 16
            bar_y = y + 23
            raw_value = agent[key]
            normalized = min(1.0, raw_value / scale) if scale else 0
            track_width = panel_width - 130
            bar_width = max(0.0, track_width * normalized)
            color = "#2563eb" if agent_index == 0 else "#16a34a"
            text = f"{raw_value:.1%}" if unit == "%" else f"{raw_value:,.0f}{unit}" if unit == " ms" else f"${raw_value:.4f}"
            lines.append(f'<text x="{x}" y="{name_y}" font-family="Arial,sans-serif" font-size="12">{escape(agent["agent"])}</text>')
            lines.append(f'<rect x="{x}" y="{bar_y}" width="{track_width:.1f}" height="14" rx="4" fill="#e5e7eb"/>')
            lines.append(f'<rect x="{x}" y="{bar_y}" width="{bar_width:.1f}" height="14" rx="4" fill="{color}"/>')
            lines.append(f'<text x="{x + panel_width - 44}" y="{bar_y + 12}" text-anchor="end" font-family="Arial,sans-serif" font-size="12">{escape(text)}</text>')
    legend_y = 455
    lines.append(f'<text x="24" y="{legend_y}" font-family="Arial,sans-serif" font-size="12" fill="#475569">Higher is better: detection rate. Lower is better: false positives, latency, and cost.</text>')
    lines.append("</svg>")
    return "\n".join(lines)


def write_evaluation_files(report: dict[str, Any], output_dir: Any) -> list[Any]:
    from pathlib import Path

    from .schemas import write_json

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    paths = [
        destination / "comparison.json",
        destination / "comparison.md",
        destination / "comparison.svg",
    ]
    write_json(paths[0], report)
    paths[1].write_text(comparison_markdown(report), encoding="utf-8")
    paths[2].write_text(comparison_svg(report), encoding="utf-8")
    return paths
