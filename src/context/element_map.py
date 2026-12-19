"""Extraction of actionable page elements from sanitized HTML."""

import json
from collections import defaultdict

from bs4 import BeautifulSoup, Tag

from .schemas import Element


_INTERACTIVE_TAGS = {"a", "button", "input", "select", "textarea"}
_INTERACTIVE_ROLES = {
    "button",
    "link",
    "textbox",
    "checkbox",
    "tab",
    "menuitem",
}
_TEXT_INPUT_TYPES = {
    "email",
    "number",
    "password",
    "search",
    "tel",
    "text",
    "url",
}
_BUTTON_INPUT_TYPES = {"button", "reset", "submit", "image"}


def _role_for(tag: Tag) -> str:
    """Return the explicit or implied accessibility role of an element."""
    explicit_role = str(tag.get("role", "")).strip().split()
    if explicit_role:
        return explicit_role[0].lower()

    name = tag.name.lower()
    if name == "a":
        return "link"
    if name == "button":
        return "button"
    if name == "textarea":
        return "textbox"
    if name == "select":
        return "combobox"
    if name == "input":
        input_type = str(tag.get("type", "text")).lower()
        if input_type in {"checkbox", "radio"}:
            return input_type
        if input_type in _BUTTON_INPUT_TYPES:
            return "button"
        if input_type in _TEXT_INPUT_TYPES:
            return "textbox"
    return "generic"


def _label_text(soup: BeautifulSoup, tag: Tag) -> str:
    """Return text from a label explicitly associated with the element."""
    element_id = tag.get("id")
    if not element_id:
        return ""
    label = soup.find("label", attrs={"for": element_id})
    return label.get_text(" ", strip=True) if isinstance(label, Tag) else ""


def _element_name(soup: BeautifulSoup, tag: Tag) -> str:
    """Resolve the accessible name using the module's documented priority."""
    candidates = [
        tag.get("aria-label", ""),
        _label_text(soup, tag),
        tag.get_text(" ", strip=True),
        tag.get("placeholder", ""),
        tag.get("title", ""),
    ]
    for candidate in candidates:
        if candidate:
            return " ".join(str(candidate).split())
    return ""


def _css_path(tag: Tag) -> str:
    """Build a stable structural CSS path for elements without useful names."""
    segments = []
    current: Tag | None = tag
    while isinstance(current, Tag):
        tag_name = current.name.lower()
        siblings = [
            sibling
            for sibling in current.parent.find_all(tag_name, recursive=False)
        ] if isinstance(current.parent, Tag) else [current]
        position = next(
            (index for index, sibling in enumerate(siblings, start=1) if sibling is current),
            1,
        )
        segments.append(f"{tag_name}:nth-of-type({position})")
        current = current.parent if isinstance(current.parent, Tag) else None
    return " > ".join(reversed(segments))


def _selector_hint(
    tag: Tag,
    role: str,
    name: str,
    occurrence: int,
) -> str:
    """Return a Playwright role locator hint or a CSS selector."""
    if role != "generic" and name:
        return (
            f"page.get_by_role({json.dumps(role)}, "
            f"name={json.dumps(name, ensure_ascii=False)}).nth({occurrence})"
        )
    if tag.get("id"):
        return f"[id={json.dumps(str(tag['id']), ensure_ascii=False)}]"
    if tag.get("name"):
        return f"[name={json.dumps(str(tag['name']), ensure_ascii=False)}]"
    return _css_path(tag)


def _state_for(tag: Tag) -> dict[str, str | bool]:
    """Collect state relevant to form controls and disabled elements."""
    state: dict[str, str | bool] = {"disabled": tag.has_attr("disabled")}
    if tag.name.lower() in {"input", "select", "textarea"}:
        state["required"] = tag.has_attr("required")
    if tag.name.lower() == "input" and str(tag.get("type", "")).lower() in {
        "checkbox",
        "radio",
    }:
        state["checked"] = tag.has_attr("checked")
    if tag.has_attr("value"):
        state["value"] = str(tag.get("value", ""))
    elif tag.name.lower() == "textarea":
        state["value"] = tag.get_text()
    elif tag.name.lower() == "select":
        selected = tag.find("option", selected=True)
        if isinstance(selected, Tag):
            state["value"] = str(
                selected.get("value", selected.get_text(" ", strip=True))
            )
    return state


def build_element_map(clean_html: str) -> list[Element]:
    """Extract interactive elements and assign deterministic page-local IDs."""
    soup = BeautifulSoup(clean_html or "", "html.parser")
    candidates = []
    for tag in soup.find_all(True):
        role = _role_for(tag)
        is_interactive = (
            tag.name.lower() in _INTERACTIVE_TAGS
            and not (
                tag.name.lower() == "input"
                and str(tag.get("type", "")).lower() == "hidden"
            )
        ) or role in _INTERACTIVE_ROLES or tag.has_attr("onclick") or tag.has_attr(
            "tabindex"
        )
        if is_interactive:
            candidates.append((tag, role, _element_name(soup, tag)))

    occurrences: dict[tuple[str, str], int] = defaultdict(int)
    elements = []
    for tag, role, name in candidates:
        occurrence_key = (role, name)
        occurrence = occurrences[occurrence_key]
        occurrences[occurrence_key] += 1
        element_id = f"e{len(elements) + 1}"
        elements.append(
            Element(
                id=element_id,
                role=role,
                name=name,
                tag=tag.name.lower(),
                state=_state_for(tag),
                selector_hint=_selector_hint(tag, role, name, occurrence),
            )
        )
    return elements


def build_accessibility_tree(elements: list[Element]) -> str:
    """Render compact one-line accessibility summaries for mapped elements."""
    lines = []
    for element in elements:
        line = f"[{element.id}] {element.role}"
        if element.name:
            line += f" {json.dumps(element.name, ensure_ascii=False)}"
        for state_name in ("required", "disabled", "checked"):
            if element.state.get(state_name) is True:
                line += f" {state_name}"
        if "value" in element.state:
            line += f" value={json.dumps(str(element.state['value']), ensure_ascii=False)}"
        lines.append(line)
    return "\n".join(lines)
