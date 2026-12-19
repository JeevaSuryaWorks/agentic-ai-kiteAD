"""Tests for HTML sanitization."""

from pathlib import Path

from bs4 import BeautifulSoup

from src.context.sanitizer import sanitize_html


FIXTURE = Path(__file__).parent / "fixtures" / "sanitizer.html"


def test_removes_nonvisible_and_hidden_content() -> None:
    clean_html = sanitize_html(FIXTURE.read_text(encoding="utf-8"))
    soup = BeautifulSoup(clean_html, "html.parser")

    for selector in ("script", "style", "svg", "noscript", "iframe", "template"):
        assert soup.find(selector) is None
    assert "private comment" not in clean_html
    assert "hidden attribute text" not in clean_html
    assert "aria hidden text" not in clean_html
    assert "display hidden text" not in clean_html
    assert "visibility hidden text" not in clean_html
    assert soup.find("input", attrs={"type": "hidden"}) is None


def test_keeps_form_content_accessible_attributes_and_collapses_whitespace() -> None:
    clean_html = sanitize_html(FIXTURE.read_text(encoding="utf-8"))
    soup = BeautifulSoup(clean_html, "html.parser")
    email = soup.find("input", attrs={"id": "email"})

    assert email is not None
    assert email.get("name") == "email"
    assert email.get("required") is not None
    assert email.get("value") == "a@b.test"
    assert email.get("aria-label") == "Email input"
    assert email.get("tabindex") == "0"
    for attribute in ("class", "style", "data-test", "onclick"):
        assert email.get(attribute) is None
    assert "Email address" in " ".join(soup.stripped_strings)
    assert "Send form" in " ".join(soup.stripped_strings)


def test_empty_and_malformed_html_are_safe() -> None:
    assert sanitize_html("") == ""
    assert "button" in sanitize_html("<button>unfinished")
