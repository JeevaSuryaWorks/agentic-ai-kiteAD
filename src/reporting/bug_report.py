import re
from pathlib import Path
from pathlib import PureWindowsPath
from typing import Any
from urllib.parse import quote, urlsplit

from .schemas import validate_trace, write_json


def _markdown(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")


def _screenshot_cell(path: str) -> str:
    if path.startswith("data:image/"):
        return f"![Screenshot]({path})"
    if urlsplit(path).scheme or path.startswith("//") or Path(path).is_absolute() or PureWindowsPath(path).is_absolute():
        return f"`{_markdown(path)}`"
    normalized_path = path.replace("\\", "/")
    return f"![Screenshot]({quote(normalized_path, safe='/._-~')})"


def create_bug_report(value: Any) -> tuple[dict[str, Any], str]:
    trace = validate_trace(value)
    report = {
        "schema_version": 1,
        "scenario_id": trace["scenario_id"],
        "title": trace["title"],
        "verified": trace["verified"],
        "plan": trace["plan"],
        "steps": trace["steps"],
        "errors": trace["errors"],
        "output": trace["output"],
        "metadata": trace.get("metadata", {}),
    }
    lines = [
        f"# Bug report: {trace['title']}",
        "",
        f"- **Scenario:** `{trace['scenario_id']}`",
        f"- **Verified:** {'Yes' if trace['verified'] else 'No'}",
        "",
        "## Plan",
        "",
        trace["plan"],
        "",
        "## Steps, expected vs. actual",
        "",
        "| Step | Action | Expected | Actual | Screenshot |",
        "| --- | --- | --- | --- | --- |",
    ]
    for step in trace["steps"]:
        action = step["action"]
        action_summary = action["type"]
        if action.get("selector"):
            action_summary += f" `{action['selector']}`"
        screenshot = step.get("screenshot", "")
        screenshot_cell = _screenshot_cell(screenshot) if screenshot else "-"
        lines.append(
            f"| {_markdown(step['name'])} | {_markdown(action_summary)} "
            f"| {_markdown(step['expected'])} | {_markdown(step['actual'])} | {screenshot_cell} |"
        )
    dom_steps = [step for step in trace["steps"] if step.get("dom")]
    if dom_steps:
        lines.extend(["", "## DOM evidence", ""])
        for step in dom_steps:
            lines.extend([f"### {_markdown(step['name'])}", "", "```html", step["dom"], "```", ""])
    lines.extend(["", "## Errors", ""])
    if trace["errors"]:
        lines.extend(f"- **{error.get('type', 'Error')}:** {error['message']}" for error in trace["errors"])
    else:
        lines.append("No errors recorded.")
    lines.extend(["", "## Output", "", trace["output"], ""])
    return report, "\n".join(lines)


def write_bug_report(value: Any, output_dir: Path) -> tuple[Path, Path]:
    report, markdown = create_bug_report(value)
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", report["scenario_id"]).strip("-")
    json_path = output_dir / f"{slug}.json"
    markdown_path = output_dir / f"{slug}.md"
    write_json(json_path, report)
    markdown_path.write_text(markdown, encoding="utf-8")
    return json_path, markdown_path
