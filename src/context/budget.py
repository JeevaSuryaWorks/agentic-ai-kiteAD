"""Token-bounded prompt context and rolling action history."""

from collections.abc import Sequence
import json
from typing import Any


def estimate_tokens(text: str) -> int:
    """Conservative, dependency-free estimate used only for context sizing."""
    return max(1, (len(text) + 2) // 3) if text else 0


def fit_observation(
    observation: dict[str, Any],
    *,
    max_tokens: int,
    preserve_elements: int = 40,
) -> dict[str, Any]:
    if max_tokens < 1 or preserve_elements < 0:
        raise ValueError("max_tokens must be positive and preserve_elements non-negative.")
    result = dict(observation)
    result["interactive_elements"] = list(result.get("interactive_elements", []))[:preserve_elements]
    original_text = str(result.get("text", ""))
    result["browser_events"] = list(result.get("browser_events", []))[-20:]
    result["text"] = original_text[: max_tokens * 3]
    result["text_truncated"] = len(original_text) > len(result["text"])
    if "sanitized_dom" in result:
        original_dom = str(result["sanitized_dom"])
        result["sanitized_dom"] = original_dom
        result["sanitized_dom_truncated"] = False

    while estimate_tokens(json.dumps(result, ensure_ascii=True)) > max_tokens and result["interactive_elements"]:
        result["interactive_elements"].pop()
    while estimate_tokens(json.dumps(result, ensure_ascii=True)) > max_tokens and result["browser_events"]:
        result["browser_events"].pop(0)
    while estimate_tokens(json.dumps(result, ensure_ascii=True)) > max_tokens:
        candidates = [
            field
            for field in ("text", "sanitized_dom")
            if isinstance(result.get(field), str) and len(result[field]) > 1
        ]
        if not candidates:
            break
        field = max(candidates, key=lambda item: len(result[item]))
        value = result[field]
        result[field] = value[: max(1, len(value) - max(1, len(value) // 5))]
        if field == "text":
            result["text_truncated"] = True
        else:
            result["sanitized_dom_truncated"] = True
    if estimate_tokens(json.dumps(result, ensure_ascii=True)) > max_tokens:
        result["url"] = str(result.get("url", ""))[: max_tokens * 2]
        result["title"] = str(result.get("title", ""))[: max_tokens * 2]
    if estimate_tokens(json.dumps(result, ensure_ascii=True)) > max_tokens:
        raise ValueError("max_tokens is too small to hold the minimum observation envelope.")
    return result


def rolling_history(
    actions: Sequence[dict[str, Any]],
    *,
    keep_last: int = 8,
    summary_chars: int = 1000,
) -> dict[str, Any]:
    if keep_last < 0 or summary_chars < 1:
        raise ValueError("keep_last must be non-negative and summary_chars positive.")
    old = list(actions[:-keep_last] if keep_last else actions)
    recent = list(actions[-keep_last:]) if keep_last else []
    summary = "; ".join(
        f"{item.get('action', 'action')}: {item.get('actual_result', '')}"
        for item in old
    )[:summary_chars]
    return {"older_steps_summary": summary, "recent_steps": recent}
