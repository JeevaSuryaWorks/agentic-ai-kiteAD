import asyncio
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.async_api import async_playwright

from src.browser.session import BrowserSession
from src.harness.models import ToolCall
from src.harness.state_reset import reset_browser_state


_PAGE = """<!doctype html>
<html><head><title>Local QA fixture</title></head>
<body>
  <h1>Checkout</h1>
  <label for="phone">Phone number</label><input id="phone" placeholder="Phone">
  <button id="submit" onclick="document.querySelector('#result').textContent='Submitted'">Submit</button>
  <p id="result">Not submitted</p>
  <script>console.error('fixture console error'); fetch('/status-500');</script>
</body></html>"""


class _FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/status-500":
            body = b"fixture failure"
            self.send_response(500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = _PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return


class BrowserIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    async def asyncSetUp(self) -> None:
        executable = os.getenv("CHROMIUM_EXECUTABLE_PATH")
        if not executable:
            playwright = await async_playwright().start()
            executable = playwright.chromium.executable_path
            await playwright.stop()
        if not Path(executable).is_file():
            self.skipTest("Chromium is not installed; run `python -m playwright install chromium`.")
        self.browser = BrowserSession(
            headless=True,
            allowed_hosts=("127.0.0.1",),
            allow_mutating_actions=True,
            executable_path=executable,
        )
        await self.browser.start()
        await self.browser.navigate(self.base_url)

    async def asyncTearDown(self) -> None:
        await self.browser.close()

    async def test_real_browser_observes_page_actions_and_runtime_errors(self):
        observation = await self.browser.observe()
        await self.browser.page.wait_for_timeout(100)
        observation = await self.browser.observe()
        phone = next(item for item in observation["interactive_elements"] if item["placeholder"] == "Phone")

        filled = await self.browser.act(
            ToolCall(name="fill", arguments={"element_id": phone["id"], "text": "555-0100"})
        )
        self.assertTrue(filled.success)
        self.assertEqual(
            await self.browser.page.locator("#phone").input_value(),
            "555-0100",
        )
        observation = await self.browser.observe()
        submit = next(item for item in observation["interactive_elements"] if item["text"] == "Submit")
        clicked = await self.browser.act(
            ToolCall(name="click", arguments={"element_id": submit["id"]})
        )
        self.assertTrue(clicked.success)
        self.assertEqual(await self.browser.page.locator("#result").inner_text(), "Submitted")
        self.assertIn("fixture console error", str(observation["browser_events"]))
        self.assertTrue(any(event["type"] == "http_error" for event in observation["browser_events"]))

    async def test_reset_clears_cookies_and_web_storage_on_real_page(self):
        await self.browser.page.evaluate(
            "() => { localStorage.setItem('test', 'local'); sessionStorage.setItem('test', 'session'); document.cookie='qa=1; path=/'; }"
        )

        await reset_browser_state(self.browser.context)

        state = await self.browser.page.evaluate(
            "() => ({local: localStorage.getItem('test'), session: sessionStorage.getItem('test'), cookie: document.cookie})"
        )
        self.assertIsNone(state["local"])
        self.assertIsNone(state["session"])
        self.assertNotIn("qa=1", state["cookie"])

    async def test_cross_origin_navigation_is_blocked(self):
        with self.assertRaises(ValueError):
            self.browser._validate_url("https://example.org/")


if __name__ == "__main__":
    unittest.main()
