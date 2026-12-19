"""Dependency-free HTML pruning for compact, safer model observations."""

from html.parser import HTMLParser
from typing import Any


_DROP_TAGS = {"script", "style", "svg", "noscript", "template", "iframe"}
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
_INTERACTIVE_TAGS = {"a", "button", "input", "select", "textarea"}
_KEEP_ATTRIBUTES = {
    "aria-label",
    "aria-labelledby",
    "href",
    "id",
    "name",
    "placeholder",
    "role",
    "type",
    "value",
}


class _PruningParser(HTMLParser):
    def __init__(self, max_elements: int) -> None:
        super().__init__(convert_charrefs=True)
        self.max_elements = max_elements
        self.parts: list[str] = []
        self.drop_depth = 0
        self.hidden_depth = 0
        self.element_index = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        if self.drop_depth:
            if tag in _DROP_TAGS:
                self.drop_depth += 1
            return
        if tag in _DROP_TAGS:
            self.drop_depth = 1
            return
        if self.hidden_depth:
            if tag not in _VOID_TAGS:
                self.hidden_depth += 1
            return
        if _is_hidden(attrs_dict):
            self.hidden_depth = 1 if tag not in _VOID_TAGS else 0
            return

        safe_attrs: list[tuple[str, str]] = []
        for key, value in attrs:
            if key.lower() not in _KEEP_ATTRIBUTES or value is None:
                continue
            if key.lower() in {"value", "href"}:
                continue
            safe_attrs.append((key.lower(), _escape_attribute(value)))
        if tag in _INTERACTIVE_TAGS and self.element_index < self.max_elements:
            safe_attrs.append(("data-agent-id", f"e{self.element_index}"))
            self.element_index += 1
        encoded = "".join(f' {name}="{value}"' for name, value in safe_attrs)
        self.parts.append(f"<{tag}{encoded}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.drop_depth or self.hidden_depth or tag in _DROP_TAGS:
            return
        attrs_dict = dict(attrs)
        if _is_hidden(attrs_dict):
            return
        safe_attrs = [
            (key.lower(), _escape_attribute(value))
            for key, value in attrs
            if key.lower() in _KEEP_ATTRIBUTES
            and value is not None
            and key.lower() not in {"value", "href"}
        ]
        if tag in _INTERACTIVE_TAGS and self.element_index < self.max_elements:
            safe_attrs.append(("data-agent-id", f"e{self.element_index}"))
            self.element_index += 1
        encoded = "".join(f' {name}="{value}"' for name, value in safe_attrs)
        self.parts.append(f"<{tag}{encoded}/>")

    def handle_endtag(self, tag: str) -> None:
        if self.drop_depth:
            if tag in _DROP_TAGS:
                self.drop_depth -= 1
            return
        if self.hidden_depth:
            if tag not in _VOID_TAGS:
                self.hidden_depth = max(0, self.hidden_depth - 1)
            return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self.drop_depth and not self.hidden_depth:
            text = " ".join(data.split())
            if text:
                self.parts.append(_escape_text(text))


def sanitize_html(html: str, *, max_chars: int = 20_000, max_elements: int = 120) -> str:
    """Strip executable/hidden markup and bound output size."""
    if max_chars < 1 or max_elements < 0:
        raise ValueError("max_chars must be positive and max_elements non-negative.")
    parser = _PruningParser(max_elements=max_elements)
    parser.feed(html)
    parser.close()
    result = " ".join(" ".join(parser.parts).split())
    return result[:max_chars]


def _is_hidden(attrs: dict[str, Any]) -> bool:
    if "hidden" in attrs or str(attrs.get("aria-hidden", "")).lower() == "true":
        return True
    style = (attrs.get("style") or "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


def _escape_attribute(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def _escape_text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
