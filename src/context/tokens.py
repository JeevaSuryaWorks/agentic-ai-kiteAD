"""Token counting and priority-based observation budget fitting."""

import os
from dataclasses import dataclass, field


def _environment_integer(name: str, default: int) -> int:
    """Read an integer configuration value, raising on invalid input."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer, got {value!r}") from error


@dataclass(frozen=True)
class TokenBudget:
    """Maximum prompt tokens and a response-generation reserve."""

    max_tokens: int = field(
        default_factory=lambda: _environment_integer("CONTEXT_MAX_TOKENS", 4000)
    )
    reserve_for_response: int = field(
        default_factory=lambda: _environment_integer(
            "CONTEXT_RESERVE_FOR_RESPONSE", 500
        )
    )

    def __post_init__(self) -> None:
        """Validate budget values at construction time."""
        if self.max_tokens < 0:
            raise ValueError("max_tokens must not be negative")
        if self.reserve_for_response < 0:
            raise ValueError("reserve_for_response must not be negative")

    @property
    def available_tokens(self) -> int:
        """Return the input-token allowance after reserving response tokens."""
        return max(0, self.max_tokens - self.reserve_for_response)


def count_tokens(text: str) -> int:
    """Count tokens with tiktoken when installed, otherwise estimate by chars."""
    try:
        import tiktoken
    except ImportError:
        return len(text) // 4

    encoding = tiktoken.get_encoding("cl100k_base")
    return len(encoding.encode(text, disallowed_special=()))


_TRUNCATION_PRIORITY = (
    "old_history_summary",
    "history_summary",
    "visible_text",
    "non_form_elements",
)
_PROTECTED_SECTIONS = {
    "url",
    "current_url",
    "errors",
    "console_errors",
    "network_errors",
    "form_fields",
    "form_elements",
}


def _truncate_prefix(text: str, max_tokens: int) -> str:
    """Keep the longest leading portion that fits the requested token count."""
    if max_tokens <= 0:
        return ""
    try:
        import tiktoken
    except ImportError:
        return text[: max_tokens * 4]

    encoding = tiktoken.get_encoding("cl100k_base")
    return encoding.decode(
        encoding.encode(text, disallowed_special=())[:max_tokens]
    )


def fit_to_budget(sections: dict, budget: TokenBudget) -> dict:
    """Trim low-priority string sections until they fit the available budget."""
    fitted = sections.copy()
    total_tokens = sum(
        count_tokens(value) for value in fitted.values() if isinstance(value, str)
    )
    excess_tokens = total_tokens - budget.available_tokens
    if excess_tokens <= 0:
        return fitted

    for section_name in _TRUNCATION_PRIORITY:
        if excess_tokens <= 0:
            break
        if section_name.lower() in _PROTECTED_SECTIONS:
            continue
        content = fitted.get(section_name)
        if not isinstance(content, str) or not content:
            continue
        current_tokens = count_tokens(content)
        target_tokens = max(0, current_tokens - excess_tokens)
        truncated = _truncate_prefix(content, target_tokens)
        fitted[section_name] = truncated
        removed_tokens = current_tokens - count_tokens(truncated)
        excess_tokens -= removed_tokens

    return fitted
