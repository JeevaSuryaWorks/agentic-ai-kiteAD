"""Pydantic schemas shared by the context engineering module."""

from typing import Union

from pydantic import BaseModel, Field


StateValue = Union[str, bool]


class Element(BaseModel):
    """A compact, actionable representation of an interactive page element."""

    id: str
    role: str
    name: str
    tag: str
    state: dict[str, StateValue] = Field(default_factory=dict)
    selector_hint: str


class ActionRecord(BaseModel):
    """One completed harness action retained in rolling context memory."""

    step: int
    action: str
    target_id: str | None = None
    target_name: str | None = None
    value: str | None = None
    outcome: str
    new_url: str | None = None
    error: str | None = None


class Observation(BaseModel):
    """Token-budgeted page context returned to the agent harness."""

    url: str
    title: str
    elements: list[Element] = Field(default_factory=list)
    tree_text: str = ""
    visible_text: str = ""
    errors: list[str] = Field(default_factory=list)
    history: str = ""
    token_stats: dict[str, Union[int, float]] = Field(default_factory=dict)

    def to_prompt(self) -> str:
        """Render the observation as a compact prompt for the agent."""
        sections = [
            f"URL: {self.url}",
            f"Title: {self.title}",
        ]
        if self.tree_text:
            sections.append(f"Elements:\n{self.tree_text}")
        if self.visible_text:
            sections.append(f"Visible text:\n{self.visible_text}")
        if self.errors:
            sections.append("Errors:\n" + "\n".join(self.errors))
        if self.history:
            sections.append(f"History:\n{self.history}")
        return "\n\n".join(sections)
