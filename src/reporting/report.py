"""Generate Markdown and JSON bug reports from validated traces."""

import json
import re
from pathlib import Path
from typing import Any

from src.reporting.schema import load_trace, validate_trace


def write_report(trace_path: str | Path, out_dir: str | Path) -> tuple[Path, Path]:
    trace = load_trace(trace_path)
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(trace["scenario_id"])
    markdown_path = output / f"{stem}.md"
    json_path = output / f"{stem}.json"
    markdown_path.write_text(render_markdown(trace), encoding="utf-8")
    json_path.write_text(
        json.dumps(trace, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path


def render_markdown(trace: dict[str, Any]) -> str:
    trace = validate_trace(trace)
    status = "Verified" if trace["verified"] else "Unverified"
    lines = [
        f"# {trace['title']}",
        "",
        f"- **Scenario:** `{trace['scenario_id']}`",
        f"- **Status:** {status}",
        "",
        "## Plan",
        "",
        _fenced(trace["plan"]),
        "",
        "## Steps",
        "",
    ]
    for index, step in enumerate(trace["steps"], start=1):
        lines.extend(
            [
                f"### {index}. {_inline(step['action'])}",
                "",
                f"- **Expected:** {step['expected_result']}",
                f"- **Actual:** {step['actual_result']}",
            ]
        )
        if step.get("assertion"):
            lines.append(f"- **Assertion:** {step['assertion']}")
        if step.get("screenshot_reference"):
            lines.append(f"- **Screenshot:** `{step['screenshot_reference']}`")
        if step.get("dom_snapshot"):
            lines.extend(["", "DOM snapshot:", "", _fenced(step["dom_snapshot"])])
        lines.append("")

    lines.extend(["## Errors", ""])
    if trace["errors"]:
        lines.extend(f"- {_inline(error)}" for error in trace["errors"])
    else:
        lines.append("None recorded.")
    lines.extend(["", "## Final output", "", _fenced(trace["final_output"]), ""])
    return "\n".join(lines)


def _safe_stem(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-_")
    return result[:100] or "bug-report"


def _fenced(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    fence = "````" if "```" in text else "```"
    return f"{fence}text\n{text}\n{fence}"


def _inline(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text.replace("\r", " ").replace("\n", " ").replace("`", "'")
