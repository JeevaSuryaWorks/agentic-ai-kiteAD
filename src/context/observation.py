"""Build a compact, token-budgeted observation from raw page data."""

import os
from collections.abc import Sequence
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .element_map import build_accessibility_tree, build_element_map
from .memory import RollingMemory
from .sanitizer import sanitize_html
from .schemas import ActionRecord, Element, Observation
from .tokens import TokenBudget, count_tokens, fit_to_budget


def _error_limit() -> int:
    """Return the maximum number of recent errors to include."""
    value = os.getenv("CONTEXT_MAX_ERRORS")
    if value is None:
        return 10
    try:
        limit = int(value)
    except ValueError as error:
        raise ValueError(
            f"CONTEXT_MAX_ERRORS must be an integer, got {value!r}"
        ) from error
    if limit < 0:
        raise ValueError("CONTEXT_MAX_ERRORS must not be negative")
    return limit


def _format_error(error: str | dict) -> str:
    """Format console or network errors as a compact one-line message."""
    if isinstance(error, str):
        return " ".join(error.split())
    method = str(error.get("method", "")).strip().upper()
    request_url = str(error.get("url", error.get("request_url", ""))).strip()
    status = error.get("status", error.get("status_code"))
    message = str(error.get("message", error.get("error", ""))).strip()
    if request_url:
        parsed_url = urlsplit(request_url)
        endpoint = (
            parsed_url.path
            if parsed_url.scheme or parsed_url.netloc
            else request_url
        )
        if parsed_url.query:
            endpoint += f"?{parsed_url.query}"
        if method and status is not None:
            return f"{method} {endpoint} -> {status}"
        if method:
            return f"{method} {endpoint}"
    return " ".join(message.split()) or " ".join(str(error).split())


def _pack_errors(
    console_errors: Sequence[str | dict] | None,
    network_errors: Sequence[str | dict] | None,
) -> list[str]:
    """Deduplicate errors by retaining their latest occurrence and cap the list."""
    recent: list[str] = []
    for error in tuple(console_errors or ()) + tuple(network_errors or ()):
        formatted = _format_error(error)
        if not formatted:
            continue
        if formatted in recent:
            recent.remove(formatted)
        recent.append(formatted)
    limit = _error_limit()
    return recent[-limit:] if limit else []


def _is_form_field(element: Element) -> bool:
    """Identify controls that must not be truncated from the observation."""
    return element.tag in {"input", "select", "textarea"} or element.role in {
        "checkbox",
        "combobox",
        "radio",
        "textbox",
    }


def _join_nonempty(*sections: str) -> str:
    """Join non-empty text sections with single newlines."""
    return "\n".join(section for section in sections if section)


def _observation_from_sections(
    url: str,
    title: str,
    errors: list[str],
    elements: list[Element],
    tree_by_element: dict[str, str],
    sections: dict[str, str],
) -> Observation:
    """Create an observation from already-fitted section strings."""
    retained_non_form_lines = set(sections["non_form_elements"].splitlines())
    retained_elements = [
        element
        for element in elements
        if _is_form_field(element)
        or tree_by_element[element.id] in retained_non_form_lines
    ]
    tree_text = "\n".join(
        tree_by_element[element.id] for element in retained_elements
    )
    history = _join_nonempty(
        sections["old_history_summary"],
        sections["recent_history"],
    )
    return Observation(
        url=url,
        title=title,
        elements=retained_elements,
        tree_text=tree_text,
        visible_text=sections["visible_text"],
        errors=errors,
        history=history,
    )


def build_observation(
    raw_html: str,
    url: str,
    title: str,
    console_errors: Sequence[str | dict] | None,
    network_errors: Sequence[str | dict] | None,
    memory: RollingMemory | None,
    budget: TokenBudget,
) -> Observation:
    """Convert raw page data to a compact harness-ready Observation."""
    clean_html = sanitize_html(raw_html)
    soup = BeautifulSoup(clean_html, "html.parser")
    visible_text = " ".join(soup.stripped_strings)
    elements = build_element_map(clean_html)
    tree_by_element = {
        element.id: build_accessibility_tree([element]) for element in elements
    }
    form_elements = [element for element in elements if _is_form_field(element)]
    non_form_elements = [element for element in elements if not _is_form_field(element)]
    errors = _pack_errors(console_errors, network_errors)

    memory_sections = memory.render_sections() if memory else {
        "old_history_summary": "",
        "recent_history": "",
    }
    sections = {
        "url": url,
        "title": title,
        "form_fields": "\n".join(tree_by_element[item.id] for item in form_elements),
        "non_form_elements": "\n".join(
            tree_by_element[item.id] for item in non_form_elements
        ),
        "visible_text": visible_text,
        "errors": "\n".join(errors),
        "old_history_summary": memory_sections["old_history_summary"],
        "recent_history": memory_sections["recent_history"],
    }
    raw_html_tokens = count_tokens(raw_html or "")
    working_budget = TokenBudget(
        max_tokens=budget.available_tokens,
        reserve_for_response=0,
    )
    previous_sections: dict[str, str] | None = None
    while True:
        fitted = fit_to_budget(sections, working_budget)
        observation = _observation_from_sections(
            url,
            title,
            errors,
            elements,
            tree_by_element,
            fitted,
        )
        prompt_tokens = count_tokens(observation.to_prompt())
        if prompt_tokens <= budget.available_tokens or fitted == previous_sections:
            break
        previous_sections = fitted
        working_budget = TokenBudget(
            max(
                0,
                working_budget.available_tokens
                - max(1, prompt_tokens - budget.available_tokens),
            ),
            reserve_for_response=0,
        )

    pruned_tokens = prompt_tokens
    reduction_pct = (
        (raw_html_tokens - pruned_tokens) * 100 / raw_html_tokens
        if raw_html_tokens
        else 0.0
    )
    observation.token_stats = {
        "raw_html_tokens": raw_html_tokens,
        "pruned_tokens": pruned_tokens,
        "reduction_pct": round(reduction_pct, 2),
        "budget_tokens": budget.available_tokens,
    }
    return observation


class ContextManager:
    """Convenience wrapper for a shared rolling memory and token budget."""

    def __init__(
        self,
        max_tokens: int | None = None,
        reserve_for_response: int | None = None,
        keep_last_n: int | None = None,
    ) -> None:
        """Create a context manager using explicit values or environment defaults."""
        budget_values = {}
        if max_tokens is not None:
            budget_values["max_tokens"] = max_tokens
        if reserve_for_response is not None:
            budget_values["reserve_for_response"] = reserve_for_response
        self.budget = TokenBudget(**budget_values)
        self.memory = RollingMemory(keep_last_n=keep_last_n)

    def add_action(self, step: ActionRecord) -> None:
        """Add a completed action to the rolling history."""
        self.memory.add(step)

    def build_observation(
        self,
        raw_html: str,
        url: str,
        title: str,
        console_errors: Sequence[str | dict] | None = None,
        network_errors: Sequence[str | dict] | None = None,
    ) -> Observation:
        """Build an observation using this manager's budget and memory."""
        return build_observation(
            raw_html=raw_html,
            url=url,
            title=title,
            console_errors=console_errors,
            network_errors=network_errors,
            memory=self.memory,
            budget=self.budget,
        )
