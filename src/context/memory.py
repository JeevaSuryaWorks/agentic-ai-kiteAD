"""Rolling action history with compact summaries for older steps."""

import os
import re
from collections.abc import Callable

from .schemas import ActionRecord


def _keep_last_from_environment() -> int:
    """Read the default recent-step count from the environment."""
    value = os.getenv("CONTEXT_KEEP_LAST_N")
    if value is None:
        return 5
    try:
        return int(value)
    except ValueError as error:
        raise ValueError(
            f"CONTEXT_KEEP_LAST_N must be an integer, got {value!r}"
        ) from error


class RollingMemory:
    """Keep recent actions in full and compress earlier actions to one line."""

    def __init__(
        self,
        keep_last_n: int | None = None,
        summarizer: Callable[[ActionRecord], str] | None = None,
    ) -> None:
        """Create rolling memory with an optional per-action summarizer."""
        self.keep_last_n = (
            _keep_last_from_environment() if keep_last_n is None else keep_last_n
        )
        if self.keep_last_n < 0:
            raise ValueError("keep_last_n must not be negative")
        self._summarizer = summarizer or self._summarize
        self._recent: list[ActionRecord] = []
        self._summaries: list[str] = []

    @staticmethod
    def _summarize(step: ActionRecord) -> str:
        """Create a concise, deterministic one-line action summary."""
        target = step.target_id or "page"
        if step.target_name:
            target += f" '{step.target_name}'"
        summary = f"Step {step.step}: {step.action} {target} -> {step.outcome}"
        if step.error:
            summary += f", error: {step.error}"
        if step.new_url:
            summary += f", {step.new_url}"
        return re.sub(r"\s+", " ", summary).strip()

    @staticmethod
    def _render_full_step(step: ActionRecord) -> str:
        """Render every action field retained in the recent full-history window."""
        target = step.target_id or "page"
        if step.target_name:
            target += f" '{step.target_name}'"
        rendered = f"Step {step.step}: {step.action} {target}"
        if step.value is not None:
            rendered += f" value={step.value!r}"
        rendered += f" -> {step.outcome}"
        if step.new_url:
            rendered += f", {step.new_url}"
        if step.error:
            rendered += f", error: {step.error}"
        return re.sub(r"\s+", " ", rendered).strip()

    def add(self, step: ActionRecord) -> None:
        """Add a completed action and summarize any step outside the window."""
        self._recent.append(step)
        while len(self._recent) > self.keep_last_n:
            older_step = self._recent.pop(0)
            self._summaries.append(
                re.sub(r"\s+", " ", self._summarizer(older_step)).strip()
            )

    def render_sections(self) -> dict[str, str]:
        """Return old summaries and recent full actions as separate sections."""
        return {
            "old_history_summary": "\n".join(self._summaries),
            "recent_history": "\n".join(
                self._render_full_step(step) for step in self._recent
            ),
        }

    def render(self) -> str:
        """Render summaries and recent full actions for prompt inclusion."""
        sections = self.render_sections()
        return "\n".join(
            section
            for section in (
                sections["old_history_summary"],
                sections["recent_history"],
            )
            if section
        )
