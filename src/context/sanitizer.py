"""HTML sanitization for compact, safe page context."""

import re

from bs4 import BeautifulSoup, Comment, NavigableString, Tag


_REMOVED_TAGS = {
    "script",
    "style",
    "svg",
    "noscript",
    "iframe",
    "template",
}
_KEPT_ATTRIBUTES = {
    "id",
    "name",
    "type",
    "role",
    "href",
    "placeholder",
    "value",
    "for",
    "required",
    "disabled",
    "checked",
    "alt",
    "title",
    "tabindex",
}
_WHITESPACE = re.compile(r"\s+")


def _has_hidden_style(style: object) -> bool:
    """Return whether an inline style hides its element."""
    for declaration in str(style).split(";"):
        property_name, separator, value = declaration.partition(":")
        if not separator:
            continue
        property_name = property_name.strip().lower()
        value = value.split("!", 1)[0].strip().lower()
        if (
            property_name == "display"
            and value == "none"
            or property_name == "visibility"
            and value == "hidden"
        ):
            return True
    return False


def sanitize_html(raw_html: str) -> str:
    """Remove non-user-facing markup and noisy attributes from raw HTML."""
    soup = BeautifulSoup(raw_html or "", "html.parser")

    for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()

    for tag in list(soup.find_all(True)):
        if not isinstance(tag, Tag) or tag.parent is None:
            continue
        if tag.name.lower() in _REMOVED_TAGS:
            tag.decompose()
            continue
        if (
            tag.has_attr("hidden")
            or str(tag.get("aria-hidden", "")).strip().lower() == "true"
            or _has_hidden_style(tag.get("style", ""))
            or tag.name.lower() == "input"
            and str(tag.get("type", "")).strip().lower() == "hidden"
        ):
            tag.decompose()

    for tag in soup.find_all(True):
        kept_attributes = {}
        for attribute, value in tag.attrs.items():
            attribute = attribute.lower()
            if attribute in _KEPT_ATTRIBUTES or attribute.startswith("aria-"):
                kept_attributes[attribute] = value
        tag.attrs = kept_attributes

    for text_node in soup.find_all(string=True):
        if isinstance(text_node, NavigableString):
            text_node.replace_with(_WHITESPACE.sub(" ", str(text_node)))

    return str(soup)
