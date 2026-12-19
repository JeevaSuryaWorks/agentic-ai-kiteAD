"""Tests for context compression metrics."""

import json
from pathlib import Path

from src.context.metrics import log_metrics, summarize_metrics
from src.context.observation import build_observation
from src.context.tokens import TokenBudget


FIXTURE = Path(__file__).parent / "fixtures" / "bloated.html"


def test_metrics_append_and_summarize_average_tokens(tmp_path: Path) -> None:
    metrics_path = tmp_path / "nested" / "context_metrics.jsonl"

    first = log_metrics(100, 25, 1, "/one", metrics_path)
    second = log_metrics(200, 50, 2, "/two", metrics_path)
    summary = summarize_metrics(metrics_path)

    assert first["reduction_pct"] == 75
    assert second["reduction_pct"] == 75
    assert summary == {
        "steps": 2,
        "average_raw_html_tokens": 150,
        "average_pruned_tokens": 37.5,
        "average_reduction_pct": 75,
    }
    records = [json.loads(line) for line in metrics_path.read_text().splitlines()]
    assert [record["step"] for record in records] == [1, 2]


def test_bloated_page_compresses_to_fewer_tokens_and_logs_metrics(
    tmp_path: Path,
) -> None:
    raw_html = FIXTURE.read_text(encoding="utf-8")
    observation = build_observation(
        raw_html=raw_html,
        url="https://example.test/catalog",
        title="Catalog",
        console_errors=[],
        network_errors=[],
        memory=None,
        budget=TokenBudget(max_tokens=1000, reserve_for_response=100),
    )

    assert observation.token_stats["pruned_tokens"] < observation.token_stats["raw_html_tokens"]
    metrics_path = tmp_path / "context_metrics.jsonl"
    log_metrics(
        int(observation.token_stats["raw_html_tokens"]),
        int(observation.token_stats["pruned_tokens"]),
        1,
        observation.url,
        metrics_path,
    )
    assert summarize_metrics(metrics_path)["average_pruned_tokens"] < summarize_metrics(
        metrics_path
    )["average_raw_html_tokens"]
