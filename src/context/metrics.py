"""Append-only context compression metrics for benchmark comparisons."""

import json
from pathlib import Path
from typing import TypedDict


class MetricsSummary(TypedDict):
    """Average token counts and reduction across logged observations."""

    steps: int
    average_raw_html_tokens: float
    average_pruned_tokens: float
    average_reduction_pct: float


def log_metrics(
    raw_html_tokens: int,
    pruned_tokens: int,
    step: int,
    url: str,
    path: str | Path = Path("reports") / "context_metrics.jsonl",
) -> dict[str, int | float | str]:
    """Append one before/after compression record to a JSONL metrics file."""
    reduction_pct = (
        (raw_html_tokens - pruned_tokens) * 100 / raw_html_tokens
        if raw_html_tokens
        else 0.0
    )
    record: dict[str, int | float | str] = {
        "raw_html_tokens": raw_html_tokens,
        "pruned_tokens": pruned_tokens,
        "reduction_pct": round(reduction_pct, 2),
        "step": step,
        "url": url,
    }
    metrics_path = Path(path)
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    with metrics_path.open("a", encoding="utf-8") as metrics_file:
        metrics_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def summarize_metrics(path: str | Path) -> MetricsSummary:
    """Return average raw and pruned tokens per logged step."""
    metrics_path = Path(path)
    raw_total = 0
    pruned_total = 0
    reduction_total = 0.0
    steps = 0
    with metrics_path.open("r", encoding="utf-8") as metrics_file:
        for line in metrics_file:
            if not line.strip():
                continue
            record = json.loads(line)
            raw_total += int(record["raw_html_tokens"])
            pruned_total += int(record["pruned_tokens"])
            reduction_total += float(record["reduction_pct"])
            steps += 1

    if not steps:
        return {
            "steps": 0,
            "average_raw_html_tokens": 0.0,
            "average_pruned_tokens": 0.0,
            "average_reduction_pct": 0.0,
        }
    return {
        "steps": steps,
        "average_raw_html_tokens": raw_total / steps,
        "average_pruned_tokens": pruned_total / steps,
        "average_reduction_pct": reduction_total / steps,
    }
