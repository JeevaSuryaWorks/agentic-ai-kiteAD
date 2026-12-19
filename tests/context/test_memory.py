"""Tests for rolling action memory."""

from src.context.memory import RollingMemory
from src.context.schemas import ActionRecord


def _step(number: int) -> ActionRecord:
    """Build a predictable action record for rolling-window tests."""
    return ActionRecord(
        step=number,
        action="clicked",
        target_id=f"e{number}",
        target_name="Login",
        outcome="OK",
        new_url="/dashboard" if number == 2 else None,
    )


def test_keeps_exactly_n_recent_steps_and_summarizes_older_steps() -> None:
    memory = RollingMemory(keep_last_n=3)
    for number in range(1, 8):
        memory.add(_step(number))

    sections = memory.render_sections()
    full_steps = sections["recent_history"].splitlines()
    summaries = sections["old_history_summary"].splitlines()

    assert len(full_steps) == 3
    assert len(summaries) == 4
    assert full_steps[0].startswith("Step 5:")
    assert summaries[1] == "Step 2: clicked e2 'Login' -> OK, /dashboard"
    assert memory.render().endswith(full_steps[-1])


def test_zero_recent_window_summarizes_every_step() -> None:
    memory = RollingMemory(keep_last_n=0)
    memory.add(_step(1))

    assert memory.render_sections()["recent_history"] == ""
    assert memory.render_sections()["old_history_summary"].startswith("Step 1:")
