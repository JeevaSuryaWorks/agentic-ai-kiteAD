import json
import unittest

from src.context.budget import estimate_tokens, fit_observation, rolling_history
from src.context.dom import sanitize_html


class ContextTests(unittest.TestCase):
    def test_sanitizer_removes_executable_hidden_and_sensitive_markup(self):
        source = (
            '<div>Visible <button onclick="evil()">Continue</button></div>'
            '<div hidden><span>Hidden nested text</span><div>Still hidden</div></div>'
            '<script>steal()</script><svg><text>svg text</text></svg>'
            '<input type="text" value="private-value" placeholder="Search">'
        )

        result = sanitize_html(source)

        self.assertIn("Visible", result)
        self.assertIn('data-agent-id="e0"', result)
        self.assertIn("placeholder=", result)
        self.assertNotIn("onclick", result)
        self.assertNotIn("Hidden nested text", result)
        self.assertNotIn("Still hidden", result)
        self.assertNotIn("steal()", result)
        self.assertNotIn("svg text", result)
        self.assertNotIn("private-value", result)

    def test_observation_fits_configured_token_budget(self):
        observation = {
            "url": "https://example.test/",
            "title": "Product",
            "text": "very long page data " * 1000,
            "sanitized_dom": "<main>" + "product form " * 1000 + "</main>",
            "interactive_elements": [{"id": f"e{i}", "text": "element" * 20} for i in range(50)],
            "browser_events": [{"type": "http_error", "message": "failed"} for _ in range(30)],
        }

        bounded = fit_observation(observation, max_tokens=300, preserve_elements=20)

        self.assertTrue(bounded["text_truncated"])
        self.assertIn("product form", bounded["sanitized_dom"])
        self.assertTrue(bounded["sanitized_dom_truncated"])
        self.assertLessEqual(estimate_tokens(json.dumps(bounded, ensure_ascii=True)), 300)

    def test_rolling_history_summarizes_old_actions_and_preserves_recent_steps(self):
        actions = [
            {"action": f"click-{index}", "actual_result": f"result-{index}"}
            for index in range(5)
        ]

        history = rolling_history(actions, keep_last=2)

        self.assertIn("click-0", history["older_steps_summary"])
        self.assertEqual(len(history["recent_steps"]), 2)


if __name__ == "__main__":
    unittest.main()
