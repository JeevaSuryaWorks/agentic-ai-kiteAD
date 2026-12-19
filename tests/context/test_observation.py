"""Tests for end-to-end observation packing."""

from pathlib import Path

from src.context import ContextManager
from src.context.memory import RollingMemory
from src.context.observation import build_observation
from src.context.schemas import ActionRecord
from src.context.tokens import TokenBudget


FIXTURE = Path(__file__).parent / "fixtures" / "elements.html"


def test_builds_observation_and_packs_deduplicated_recent_errors() -> None:
    raw_html = FIXTURE.read_text(encoding="utf-8")
    observation = build_observation(
        raw_html=raw_html,
        url="https://example.test/orders",
        title="Orders",
        console_errors=["TypeError: failed", "TypeError: failed"],
        network_errors=[
            {"method": "POST", "url": "https://example.test/api/orders", "status": 500},
            {"method": "GET", "url": "/api/profile", "status_code": 404},
        ],
        memory=RollingMemory(),
        budget=TokenBudget(max_tokens=2000, reserve_for_response=100),
    )

    assert observation.url == "https://example.test/orders"
    assert observation.title == "Orders"
    assert len(observation.errors) == 3
    assert "POST /api/orders -> 500" in observation.errors
    assert observation.errors.count("TypeError: failed") == 1
    assert "[e1] textbox" in observation.tree_text
    assert observation.token_stats["raw_html_tokens"] > 0


def test_budget_never_drops_url_errors_or_form_fields() -> None:
    observation = build_observation(
        raw_html='<label for="email">Email</label><input id="email" required>',
        url="https://example.test/current",
        title="Page",
        console_errors=["console failure"],
        network_errors=[],
        memory=None,
        budget=TokenBudget(max_tokens=1, reserve_for_response=0),
    )

    assert observation.url == "https://example.test/current"
    assert observation.errors == ["console failure"]
    assert len(observation.elements) == 1
    assert '[e1] textbox "Email" required' in observation.tree_text


def test_context_manager_shares_action_memory_and_budget() -> None:
    manager = ContextManager(max_tokens=1000, reserve_for_response=100, keep_last_n=2)
    manager.add_action(
        ActionRecord(step=1, action="navigate", outcome="OK", new_url="/home")
    )

    observation = manager.build_observation(
        raw_html="<main>Welcome</main>",
        url="https://example.test/home",
        title="Home",
    )

    assert "Step 1: navigate page -> OK, /home" in observation.history
    assert observation.token_stats["budget_tokens"] == 900


def test_prompt_fits_available_budget_when_trimmable_content_can_be_reduced() -> None:
    budget = TokenBudget(max_tokens=80, reserve_for_response=0)
    observation = build_observation(
        raw_html=f"<main>{'catalog item ' * 300}</main>",
        url="https://example.test/",
        title="Catalog",
        console_errors=[],
        network_errors=[],
        memory=None,
        budget=budget,
    )

    assert observation.token_stats["pruned_tokens"] <= budget.available_tokens
