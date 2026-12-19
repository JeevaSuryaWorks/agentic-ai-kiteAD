"""Tests for interactive element mapping."""

from pathlib import Path

from src.context.element_map import (
    build_accessibility_tree,
    build_element_map,
)
from src.context.sanitizer import sanitize_html


FIXTURE = Path(__file__).parent / "fixtures" / "elements.html"


def test_element_ids_are_deterministic_and_unique() -> None:
    clean_html = sanitize_html(FIXTURE.read_text(encoding="utf-8"))
    first = build_element_map(clean_html)
    second = build_element_map(clean_html)

    assert [element.id for element in first] == ["e1", "e2", "e3", "e4", "e5", "e6"]
    assert [element.id for element in first] == [element.id for element in second]
    assert len({element.id for element in first}) == len(first)


def test_names_states_and_locator_hints_are_resolved() -> None:
    elements = build_element_map(
        sanitize_html(FIXTURE.read_text(encoding="utf-8"))
    )
    phone, email, sign_in, details, unnamed, terms = elements

    assert phone.name == "Phone Number"
    assert phone.state["required"] is True
    assert "get_by_role" in phone.selector_hint
    assert email.name == "Work email"
    assert sign_in.name == "Sign in"
    assert details.role == "tab"
    assert unnamed.selector_hint == '[id="target"]'
    assert terms.state["checked"] is True
    assert terms.state["disabled"] is True


def test_accessibility_tree_is_compact_and_direct_onclick_is_supported() -> None:
    elements = build_element_map(
        '<div onclick="run()">Run action</div><input aria-label="Phone" required>'
    )

    assert elements[0].id == "e1"
    assert elements[1].id == "e2"
    assert '[e2] textbox "Phone" required' in build_accessibility_tree(elements)
