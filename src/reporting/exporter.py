"""Export verified trace actions as a standalone Playwright TypeScript spec."""

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from src.reporting.schema import load_trace

_SUPPORTED = {
    "navigate",
    "click",
    "fill",
    "check",
    "uncheck",
    "select_option",
    "press",
    "expect_text",
    "screenshot",
}


def export_playwright(
    trace_path: str | Path,
    output_path: str | Path,
    *,
    base_url: str | None = None,
) -> Path:
    trace = load_trace(trace_path)
    if trace["verified"] is not True:
        raise ValueError("Only traces with verified=true can be exported.")
    base_url = base_url or os.getenv("DEMO_STAGING_BASE_URL")
    if base_url:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("base_url must be an absolute HTTP(S) URL.")
    statements: list[str] = []
    uses_relative = False
    for index, step in enumerate(trace["steps"], start=1):
        action, arguments = _action(step["action"])
        if action not in _SUPPORTED:
            raise ValueError(f"Unsupported trace action at step {index}: {action}")
        statement, relative = _statement(action, arguments, index, step)
        uses_relative = uses_relative or relative
        statements.append(f"  {statement}")
    replay_assertions = trace.get("replay_assertions", [])
    has_action_assertion = any(
        _action(step["action"])[0] == "expect_text" for step in trace["steps"]
    )
    if not replay_assertions and not has_action_assertion:
        raise ValueError("A replayable trace must include at least one deterministic assertion.")
    for assertion in replay_assertions:
        statements.append(f"  {_assertion_statement(assertion)}")
    if uses_relative and not base_url:
        raise ValueError(
            "Relative trace URLs require --base-url or DEMO_STAGING_BASE_URL."
        )
    else:
        fallback = json.dumps(base_url)

    prelude = ""
    if uses_relative:
        prelude = (
            "const baseUrl = process.env.DEMO_STAGING_BASE_URL ?? "
            f"{fallback};\n"
            "if (!baseUrl) throw new Error('Set DEMO_STAGING_BASE_URL for relative trace URLs.');\n"
            "const resolveUrl = (value: string) => new URL(value, baseUrl).toString();\n\n"
        )
    test_title = json.dumps(f"{trace['scenario_id']}: {trace['title']}", ensure_ascii=False)
    source = (
        "import { test, expect } from '@playwright/test';\n\n"
        f"{prelude}"
        f"test({test_title}, async ({'{ page }'}) => {{\n"
        + "\n".join(statements)
        + "\n});\n"
    )
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(source, encoding="utf-8")
    return destination


def _action(value: str | dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if isinstance(value, str):
        return value, {}
    name = value.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError("Object actions require a non-empty name.")
    arguments = value.get("arguments", value.get("args", {}))
    if not isinstance(arguments, dict):
        raise ValueError(f"Arguments for action {name} must be an object.")
    if not arguments:
        arguments = {
            key: value[key]
            for key in ("url", "selector", "value", "key", "text", "path", "exact")
            if key in value
        }
    return name, arguments


def _statement(
    action: str,
    args: dict[str, Any],
    index: int,
    step: dict[str, Any],
) -> tuple[str, bool]:
    if action == "navigate":
        url = _required_string(args, "url", action)
        parsed = urlsplit(url)
        relative = not bool(parsed.scheme)
        if url.startswith("//") or (parsed.scheme and parsed.scheme not in {"http", "https"}):
            raise ValueError("navigate URLs must be relative paths or absolute HTTP(S) URLs.")
        if parsed.username or parsed.password:
            raise ValueError("navigate URLs may not contain embedded credentials.")
        target = f"resolveUrl({json.dumps(url)})" if relative else json.dumps(url)
        return f"await page.goto({target});", relative
    if action in {"click", "fill", "check", "uncheck", "select_option", "press"}:
        locator = _locator(args, step)
        if action == "click":
            return f"await {locator}.click();", False
        if action == "check":
            return f"await {locator}.check();", False
        if action == "uncheck":
            return f"await {locator}.uncheck();", False
        if action == "fill":
            value = args.get("value", args.get("text"))
            if not isinstance(value, str):
                raise ValueError("fill requires a string value or text.")
            return f"await {locator}.fill({json.dumps(value)});", False
        if action == "select_option":
            return f"await {locator}.selectOption({json.dumps(_required_string(args, 'value', action))});", False
        return f"await {locator}.press({json.dumps(_required_string(args, 'key', action))});", False
    if action == "expect_text":
        text = _required_string(args, "text", action)
        exact = "true" if args.get("exact", True) is True else "false"
        return f"await expect(page.getByText({json.dumps(text)}, {{ exact: {exact} }})).toBeVisible();", False
    if action == "screenshot":
        path = args.get("path", f"screenshots/step-{index}.png")
        if not isinstance(path, str) or not path or Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError("Screenshot output path must be a safe relative path.")
        return f"await page.screenshot({{ path: {json.dumps(path)}, fullPage: true }});", False
    raise ValueError(f"Unsupported action: {action}")


def _locator(args: dict[str, Any], step: dict[str, Any]) -> str:
    selector = args.get("selector")
    if isinstance(selector, str) and selector:
        return f"page.locator({json.dumps(selector)})"
    element_id = args.get("element_id")
    snapshot = step.get("dom_snapshot")
    if not isinstance(element_id, str) or not isinstance(snapshot, str):
        raise ValueError("Element actions require a selector or captured element id and DOM snapshot.")
    try:
        observation = json.loads(snapshot)
    except json.JSONDecodeError as exc:
        raise ValueError("DOM snapshot for an element action is invalid JSON.") from exc
    elements = observation.get("interactive_elements", []) if isinstance(observation, dict) else []
    element = next(
        (item for item in elements if isinstance(item, dict) and item.get("id") == element_id),
        None,
    )
    if element is None:
        raise ValueError(f"Element id {element_id!r} is absent from the captured observation.")
    label = element.get("label")
    placeholder = element.get("placeholder")
    text = element.get("text")
    tag = element.get("tag")
    role = element.get("role") or {
        "a": "link",
        "button": "button",
    }.get(tag)
    if isinstance(label, str) and label:
        return f"page.getByLabel({json.dumps(label)})"
    if isinstance(placeholder, str) and placeholder:
        return f"page.getByPlaceholder({json.dumps(placeholder)})"
    if isinstance(role, str) and role and isinstance(text, str) and text:
        return f"page.getByRole({json.dumps(role)}, {{ name: {json.dumps(text)} }})"
    if isinstance(text, str) and text:
        return f"page.getByText({json.dumps(text)})"
    raise ValueError(f"Element id {element_id!r} lacks a safe accessible locator.")


def _required_string(args: dict[str, Any], field: str, action: str) -> str:
    value = args.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{action} requires a non-empty {field}.")
    return value


def _assertion_statement(assertion: dict[str, Any]) -> str:
    value = json.dumps(assertion["value"])
    if assertion["kind"] == "text_visible":
        return f"await expect(page.getByText({value})).toBeVisible();"
    if assertion["kind"] == "text_absent":
        return f"await expect(page.getByText({value})).toHaveCount(0);"
    if assertion["kind"] == "url_contains":
        return f"await expect(page.url()).toContain({value});"
    raise ValueError(f"Unsupported replay assertion: {assertion['kind']}")
