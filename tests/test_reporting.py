import json
import tempfile
import unittest
from pathlib import Path

from src.reporting.evaluate import EvaluationValidationError, compare_evaluations
from src.reporting.exporter import export_playwright
from src.reporting.report import write_report
from src.reporting.schema import TraceValidationError, load_trace, validate_trace


def _trace(*, verified=True):
    return {
        "schema_version": 1,
        "scenario_id": "checkout-001",
        "title": "Checkout validates a missing phone number",
        "verified": verified,
        "plan": "Submit checkout with a blank phone number.",
        "replay_assertions": [
            {"kind": "text_visible", "value": "Phone is required"},
        ],
        "steps": [
            {
                "action": {
                    "name": "navigate",
                    "arguments": {"url": "/checkout"},
                },
                "expected_result": "Checkout page loads.",
                "actual_result": "Checkout page loaded.",
                "dom_snapshot": json.dumps(
                    {
                        "interactive_elements": [
                            {
                                "id": "e0",
                                "tag": "input",
                                "role": "",
                                "label": "Phone number",
                                "placeholder": "Phone",
                                "text": "",
                            }
                        ]
                    }
                ),
            },
            {
                "action": {
                    "name": "fill",
                    "arguments": {"element_id": "e0", "text": ""},
                },
                "expected_result": "Phone field remains empty.",
                "actual_result": "Phone field was left blank.",
                "dom_snapshot": json.dumps(
                    {
                        "interactive_elements": [
                            {
                                "id": "e0",
                                "tag": "input",
                                "role": "",
                                "label": "Phone number",
                                "placeholder": "Phone",
                                "text": "",
                            }
                        ]
                    }
                ),
            },
            {
                "action": {
                    "name": "expect_text",
                    "arguments": {"text": "Phone is required"},
                },
                "expected_result": "Required-field validation appears.",
                "actual_result": "Validation appeared.",
                "assertion": "Required-field validation was visible.",
            },
        ],
        "errors": [],
        "final_output": {"status": "verified"},
    }


class ReportingTests(unittest.TestCase):
    def test_trace_report_and_verified_playwright_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            trace_path = root / "trace.json"
            trace_path.write_text(json.dumps(_trace()), encoding="utf-8")

            report_paths = write_report(trace_path, root / "reports")
            spec = export_playwright(
                trace_path,
                root / "captured.spec.ts",
                base_url="https://staging.example",
            )

            report = report_paths[0].read_text(encoding="utf-8")
            source = spec.read_text(encoding="utf-8")
            self.assertIn("Checkout validates", report)
            self.assertIn("checkout-001: Checkout validates", source)
            self.assertIn("new URL", source)
            self.assertIn("https://staging.example", source)
            self.assertIn('page.getByLabel("Phone number")', source)
            self.assertIn('page.getByText("Phone is required")', source)

    def test_unverified_trace_cannot_be_exported_and_bad_schema_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unverified = root / "unverified.json"
            unverified.write_text(json.dumps(_trace(verified=False)), encoding="utf-8")
            with self.assertRaises(ValueError):
                export_playwright(unverified, root / "unverified.spec.ts")
            with self.assertRaises(TraceValidationError):
                validate_trace({"schema_version": True})

    def test_relative_urls_require_a_base_url_and_trace_loader_uses_real_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.json"
            path.write_text(json.dumps(_trace()), encoding="utf-8")
            self.assertEqual(load_trace(path)["scenario_id"], "checkout-001")
            with self.assertRaises(ValueError):
                export_playwright(path, Path(directory) / "relative.spec.ts")

    def test_trace_without_a_deterministic_assertion_cannot_be_exported(self):
        trace = _trace()
        trace["steps"] = trace["steps"][:2]
        trace["replay_assertions"] = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.json"
            path.write_text(json.dumps(trace), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "deterministic assertion"):
                export_playwright(
                    path,
                    Path(directory) / "unasserted.spec.ts",
                    base_url="https://staging.example",
                )

    def test_evaluator_requires_measured_complete_runs_and_computes_rates(self):
        dataset = {
            "scenarios": [
                {"id": "bug", "route": "/checkout", "prompt": "Find missing phone validation", "bug_present": True, "expected_bug": "No validation"},
                {"id": "clean", "route": "/login", "prompt": "Check login", "bug_present": False},
            ]
        }
        runs = {
            "runs": [
                {
                    "agent": "agent-a",
                    "avg_latency_ms": 100,
                    "input_tokens": 20,
                    "output_tokens": 5,
                    "token_cost_usd": 0.001,
                    "results": [
                        {"scenario_id": "bug", "bug_detected": True},
                        {"scenario_id": "clean", "bug_detected": False},
                    ],
                },
                {
                    "agent": "agent-b",
                    "avg_latency_ms": 120,
                    "input_tokens": 30,
                    "output_tokens": 6,
                    "token_cost_usd": 0.002,
                    "results": [
                        {"scenario_id": "bug", "bug_detected": False},
                        {"scenario_id": "clean", "bug_detected": True},
                    ],
                },
            ]
        }

        comparison = compare_evaluations(dataset, runs)

        self.assertEqual(comparison["agents"][0]["detection_rate"], 1.0)
        self.assertEqual(comparison["agents"][0]["false_positive_rate"], 0.0)
        self.assertEqual(comparison["agents"][1]["detection_rate"], 0.0)
        self.assertEqual(comparison["agents"][1]["false_positive_rate"], 1.0)

    def test_evaluator_rejects_missing_scenarios_and_non_finite_metrics(self):
        dataset = {
            "scenarios": [
                {"id": "bug", "route": "/", "prompt": "Find a bug", "bug_present": True, "expected_bug": "broken"},
                {"id": "clean", "route": "/", "prompt": "No bug", "bug_present": False},
            ]
        }
        incomplete_runs = {"runs": []}
        with self.assertRaises(EvaluationValidationError):
            compare_evaluations(dataset, incomplete_runs)


if __name__ == "__main__":
    unittest.main()
