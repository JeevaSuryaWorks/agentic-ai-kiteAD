import unittest

from src.harness.provider import LLMClient, PlannedAction


class ProviderParsingTests(unittest.TestCase):
    def test_parses_groq_json_and_measured_token_usage(self):
        text, input_tokens, output_tokens = LLMClient._parse_groq(
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"name":"wait","arguments":{"milliseconds":100},'
                                '"expected_result":"The page settles."}'
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 15},
            }
        )

        decision = PlannedAction.model_validate_json(text)
        self.assertEqual(decision.name, "wait")
        self.assertEqual(input_tokens, 120)
        self.assertEqual(output_tokens, 15)

    def test_parses_gemini_json_and_measured_token_usage(self):
        text, input_tokens, output_tokens = LLMClient._parse_gemini(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"name":"scroll","arguments":{"amount":300},'
                                        '"expected_result":"More content is visible."}'
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 80, "candidatesTokenCount": 12},
            }
        )

        decision = PlannedAction.model_validate_json(text)
        self.assertEqual(decision.name, "scroll")
        self.assertEqual(input_tokens + output_tokens, 92)

    def test_missing_provider_usage_is_an_explicit_error(self):
        with self.assertRaises(RuntimeError):
            LLMClient._parse_groq({"choices": [{"message": {"content": "{}"}}]})


if __name__ == "__main__":
    unittest.main()
