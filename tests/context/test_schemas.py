"""Tests for context data models."""

from src.context.schemas import ActionRecord, Element, Observation


def test_observation_defaults_and_prompt_rendering() -> None:
    observation = Observation(
        url="https://example.test/",
        title="Example",
        elements=[
            Element(
                id="e1",
                role="button",
                name="Continue",
                tag="button",
                selector_hint='role=button[name="Continue"]',
            )
        ],
        tree_text='[e1] button "Continue"',
        visible_text="Welcome",
        errors=["GET /api -> 500"],
        history="Step 1: clicked e1 'Continue' -> OK",
    )

    prompt = observation.to_prompt()
    assert "URL: https://example.test/" in prompt
    assert 'Elements:\n[e1] button "Continue"' in prompt
    assert "GET /api -> 500" in prompt
    assert observation.token_stats == {}


def test_action_record_optional_fields_default_to_none() -> None:
    record = ActionRecord(step=1, action="navigate", outcome="OK")

    assert record.target_id is None
    assert record.error is None
