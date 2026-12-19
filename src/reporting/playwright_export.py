import json
import os
from typing import Any
from urllib.parse import urlsplit

from .schemas import DataError, validate_trace


def _string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _action_code(action: dict[str, Any], base_url: str | None) -> str:
    action_type = action["type"]
    selector = action.get("selector")
    if action_type == "navigate":
        url = action.get("url")
        if not isinstance(url, str) or not url:
            raise DataError("navigate action requires a non-empty url")
        if url.startswith(("http://", "https://")):
            return f"await page.goto({_string(url)});"
        if not base_url:
            raise DataError(
                "A staging base URL is required for relative navigation URLs; "
                "pass --base-url or set DEMO_STAGING_BASE_URL"
            )
        return f"await page.goto(new URL({_string(url)}, baseUrl).toString());"
    if action_type == "screenshot":
        path = action.get("path")
        if not isinstance(path, str) or not path:
            raise DataError("screenshot action requires a non-empty path")
        return f"await page.screenshot({{ path: {_string(path)}, fullPage: true }});"
    if not isinstance(selector, str) or not selector:
        raise DataError(f"{action_type} action requires a non-empty selector")
    locator = f"page.locator({_string(selector)})"
    if action_type == "click":
        return f"await {locator}.click();"
    if action_type in ("fill", "select_option", "press"):
        value = action.get("value")
        if not isinstance(value, str):
            raise DataError(f"{action_type} action requires a string value")
        method = {"fill": "fill", "select_option": "selectOption", "press": "press"}[action_type]
        return f"await {locator}.{method}({_string(value)});"
    if action_type in ("check", "uncheck"):
        return f"await {locator}.{action_type}();"
    if action_type == "expect_text":
        expected = action.get("value")
        if not isinstance(expected, str):
            raise DataError("expect_text action requires a string value")
        return f"await expect({locator}).toContainText({_string(expected)});"
    raise DataError(f"Unsupported Playwright action type: {action_type}")


def trace_to_playwright(value: Any, base_url: str | None = None) -> str:
    trace = validate_trace(value)
    if not trace["verified"]:
        raise DataError("Only verified traces can be exported as Playwright tests")
    resolved_base_url = base_url or os.environ.get("DEMO_STAGING_BASE_URL")
    if resolved_base_url:
        parsed_url = urlsplit(resolved_base_url)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            raise DataError("The staging base URL must be an absolute HTTP or HTTPS URL")
    lines = [
        'import { test, expect } from "@playwright/test";',
        "",
        f"const baseUrl = process.env.DEMO_STAGING_BASE_URL ?? {_string(resolved_base_url or '')};",
        "",
        f"test({_string(trace['title'])}, async ({{ page }}) => {{",
    ]
    for step in trace["steps"]:
        lines.append(f"  await test.step({_string(step['name'])}, async () => {{")
        lines.append(f"    {_action_code(step['action'], resolved_base_url)}")
        assertion = step.get("assertion")
        if assertion:
            lines.append(
                f"    await expect(page.locator({_string(assertion['selector'])}))"
                f".toContainText({_string(assertion['expected'])});"
            )
        lines.append("  });")
    lines.extend(["});", ""])
    return "\n".join(lines)
