"""Tests for token counting and budget fitting."""

import pytest

from src.context import tokens
from src.context.tokens import TokenBudget, count_tokens, fit_to_budget


def test_fits_by_cutting_history_then_visible_text_then_non_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tokens, "count_tokens", len)
    monkeypatch.setattr(tokens, "_truncate_prefix", lambda text, limit: text[:limit])
    sections = {
        "old_history_summary": "h" * 10,
        "visible_text": "v" * 10,
        "non_form_elements": "e" * 10,
        "form_fields": "f" * 3,
        "errors": "x" * 3,
        "url": "u",
    }

    fitted = fit_to_budget(sections, TokenBudget(max_tokens=25, reserve_for_response=0))

    assert fitted["old_history_summary"] == ""
    assert fitted["visible_text"] == "v" * 8
    assert fitted["non_form_elements"] == "e" * 10
    assert fitted["form_fields"] == sections["form_fields"]
    assert fitted["errors"] == sections["errors"]
    assert fitted["url"] == sections["url"]


def test_protected_sections_are_never_truncated_even_over_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tokens, "count_tokens", len)
    monkeypatch.setattr(tokens, "_truncate_prefix", lambda text, limit: text[:limit])
    sections = {
        "current_url": "https://example.test/",
        "console_errors": "console error",
        "network_errors": "POST /api -> 500",
        "form_fields": "required email",
        "visible_text": "page content",
    }

    fitted = fit_to_budget(sections, TokenBudget(max_tokens=1, reserve_for_response=0))

    for section in ("current_url", "console_errors", "network_errors", "form_fields"):
        assert fitted[section] == sections[section]
    assert fitted["visible_text"] == ""


def test_count_tokens_returns_nonnegative_count() -> None:
    assert count_tokens("") == 0
    assert count_tokens("some text") >= 0


def test_token_budget_rejects_negative_values() -> None:
    with pytest.raises(ValueError, match="max_tokens"):
        TokenBudget(max_tokens=-1)
