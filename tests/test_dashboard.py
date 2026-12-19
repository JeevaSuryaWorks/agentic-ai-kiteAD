import json
import os
from http.server import ThreadingHTTPServer
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from src.dashboard.server import DashboardHandler


class DashboardAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def test_dashboard_assets_and_health_are_served_from_loopback(self):
        with urlopen(f"{self.base_url}/", timeout=5) as response:
            page = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("KITE", page)
            self.assertIn("/assets/app.js", page)
        with urlopen(f"{self.base_url}/assets/app.js", timeout=5) as response:
            self.assertIn("confirm_page_data_sharing", response.read().decode("utf-8"))
        with urlopen(f"{self.base_url}/health", timeout=5) as response:
            self.assertEqual(json.loads(response.read()), {"status": "ok"})

    def test_configuration_never_returns_provider_credentials(self):
        environment = {
            "LLM_PROVIDER": "gemini",
            "LLM_MODEL": "test-model",
            "GEMINI_API": "not-a-real-credential",
            "LLM_INPUT_USD_PER_MILLION": "0",
            "LLM_OUTPUT_USD_PER_MILLION": "0",
            "ALLOW_PAGE_DATA_TO_LLM": "false",
        }
        with patch.dict(os.environ, environment):
            with urlopen(f"{self.base_url}/api/config", timeout=5) as response:
                body = response.read().decode("utf-8")
        self.assertNotIn("not-a-real-credential", body)
        config = json.loads(body)
        self.assertTrue(config["provider_configured"])
        self.assertFalse(config["page_data_sharing_enabled"])

    def test_run_requires_server_data_consent_as_well_as_ui_confirmation(self):
        body = json.dumps(
            {
                "url": "https://staging.example",
                "story": "Inspect the sign-in flow.",
                "confirm_page_data_sharing": True,
            }
        ).encode("utf-8")
        request = Request(
            f"{self.base_url}/api/runs",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with patch.dict(os.environ, {"ALLOW_PAGE_DATA_TO_LLM": "false"}):
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)
        self.assertEqual(error.exception.code, 400)
        self.assertIn("server must also enable", error.exception.read().decode("utf-8"))
        error.exception.close()

    def test_run_is_rejected_when_provider_is_not_configured(self):
        body = json.dumps(
            {
                "url": "https://staging.example",
                "story": "Inspect the sign-in flow.",
                "confirm_page_data_sharing": True,
            }
        ).encode("utf-8")
        request = Request(
            f"{self.base_url}/api/runs",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        configuration = {
            "ALLOW_PAGE_DATA_TO_LLM": "true",
            "LLM_PROVIDER": "",
            "GEMINI_API": "",
            "GROQ_API": "",
            "LLM_MODEL": "",
            "LLM_INPUT_USD_PER_MILLION": "",
            "LLM_OUTPUT_USD_PER_MILLION": "",
        }
        with patch.dict(os.environ, configuration):
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)
        self.assertEqual(error.exception.code, 400)
        self.assertIn("Configure a supported provider", error.exception.read().decode("utf-8"))
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
