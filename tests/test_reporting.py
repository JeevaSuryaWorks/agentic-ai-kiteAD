import unittest
from contextlib import redirect_stderr
from io import StringIO

from src.reporting.cli import main
from src.reporting.bug_report import create_bug_report
from src.reporting.evaluation import comparison_svg, evaluate
from src.reporting.playwright_export import trace_to_playwright
from src.reporting.schemas import DataError


TRACE = {
    "schema_version": 1,
    "scenario_id": "recorded-run-1",
    "title": "Recorded browser run",
    "verified": True,
    "plan": "Execute the recorded user workflow.",
    "steps": [
        {
            "name": "Open the recorded route",
            "action": {"type": "navigate", "url": "/"},
            "expected": "The page loads.",
            "actual": "The page loads.",
            "assertion": {"type": "text", "selector": "main", "expected": "Ready"},
            "dom": "<main>Ready</main>",
            "screenshot": "run-artifacts/step-1.png",
        }
    ],
    "errors": [],
    "output": "Run completed.",
}

DATASET = {
    "name": "Recorded application evaluation",
    "scenarios": [
        {
            "id": "recorded-bug",
            "route": "/bug",
            "prompt": "Run the documented workflow and check the recorded expected behavior.",
            "bug_present": True,
            "expected_bug": "Verified behavior does not match the acceptance criterion.",
        },
        {
            "id": "recorded-clean",
            "route": "/healthy",
            "prompt": "Run the documented healthy workflow and check the recorded expected behavior.",
            "bug_present": False,
            "expected_bug": None,
        },
    ],
}

RUNS = {
    "runs": [
        {
            "agent": "Agent A",
            "avg_latency_ms": 1400,
            "input_tokens": 500,
            "output_tokens": 100,
            "token_cost_usd": 0.002,
            "metadata": {"run_id": "recorded-run-a", "environment": "staging"},
            "results": [
                {"scenario_id": "recorded-bug", "bug_detected": True},
                {"scenario_id": "recorded-clean", "bug_detected": False},
            ],
        },
        {
            "agent": "Agent B",
            "avg_latency_ms": 1900,
            "input_tokens": 400,
            "output_tokens": 120,
            "token_cost_usd": 0.003,
            "results": [
                {"scenario_id": "recorded-bug", "bug_detected": False},
                {"scenario_id": "recorded-clean", "bug_detected": True},
            ],
        },
    ]
}


class ReportingTests(unittest.TestCase):
    def test_bug_report_contains_recorded_evidence(self):
        report, markdown = create_bug_report(TRACE)
        self.assertEqual(report["scenario_id"], "recorded-run-1")
        self.assertIn("![Screenshot](run-artifacts/step-1.png)", markdown)
        self.assertIn("<main>Ready</main>", markdown)

    def test_playwright_export_uses_verified_trace_assertions(self):
        spec = trace_to_playwright(TRACE, "https://staging.example")
        self.assertIn('new URL("/", baseUrl)', spec)
        self.assertIn('toContainText("Ready")', spec)
        with self.assertRaisesRegex(DataError, "staging base URL is required"):
            trace_to_playwright(TRACE)
        with self.assertRaisesRegex(DataError, "Only verified traces"):
            trace_to_playwright(dict(TRACE, verified=False))

    def test_evaluate_requires_explicit_dataset_and_run_files(self):
        with redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit) as result:
                main(["evaluate", "--runs", "recorded-runs.json"])
        self.assertEqual(result.exception.code, 2)

    def test_evaluator_scores_measured_run_fields(self):
        report = evaluate(DATASET, RUNS)
        agent_a, agent_b = report["agents"]
        self.assertEqual(report["scenario_count"], 2)
        self.assertEqual(agent_a["detection_rate"], 1.0)
        self.assertEqual(agent_a["false_positive_rate"], 0.0)
        self.assertEqual(agent_a["avg_latency_ms"], 1400)
        self.assertEqual(agent_a["total_tokens"], 600)
        self.assertEqual(agent_a["token_cost_usd"], 0.002)
        self.assertEqual(agent_a["metadata"]["run_id"], "recorded-run-a")
        self.assertEqual(agent_b["detection_rate"], 0.0)
        self.assertEqual(agent_b["false_positive_rate"], 1.0)
        self.assertIn("<svg", comparison_svg(report))

    def test_evaluator_rejects_missing_results_and_non_finite_metrics(self):
        incomplete = {"runs": [dict(RUNS["runs"][0], results=[]), RUNS["runs"][1]]}
        with self.assertRaisesRegex(DataError, "must have one result per scenario"):
            evaluate(DATASET, incomplete)
        invalid_metric = {"runs": [dict(RUNS["runs"][0], avg_latency_ms=float("nan")), RUNS["runs"][1]]}
        with self.assertRaisesRegex(DataError, "avg_latency_ms"):
            evaluate(DATASET, invalid_metric)


if __name__ == "__main__":
    unittest.main()
