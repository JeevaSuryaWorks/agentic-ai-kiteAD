import unittest

from src.harness.models import (
    ActionResult,
    AgentState,
    HarnessConfig,
    RunStatus,
    ToolCall,
    VerificationResult,
)
from src.harness.orchestrator import AgentOrchestrator
from src.harness.retry import LLMTimeoutError, PageLoadError
from src.harness.state_reset import reset_browser_state


class FakePlanner:
    def __init__(self, calls: list[ToolCall]) -> None:
        self.calls = calls
        self.index = 0

    async def plan(self, state: AgentState):
        call = self.calls[min(self.index, len(self.calls) - 1)]
        self.index += 1
        return call


class FlakyPlanner(FakePlanner):
    async def plan(self, state: AgentState):
        self.index += 1
        if self.index == 1:
            raise LLMTimeoutError("temporary model timeout")
        return self.calls[0]


class FakeActor:
    def __init__(self) -> None:
        self.calls = []
        self.fail_once = True

    async def act(self, call):
        self.calls.append(call)
        if self.fail_once:
            self.fail_once = False
            raise PageLoadError("temporary navigation failure")
        return ActionResult(success=True, output={"url": "https://example.test"})


class TokenActor:
    async def act(self, call):
        return ActionResult(success=True, tokens_used=5)


class CostActor:
    async def act(self, call):
        return ActionResult(success=True, cost_usd=0.1)


class FakeObserver:
    async def observe(self):
        return {"page": "ready"}


class FakeVerifier:
    def __init__(self) -> None:
        self.calls = 0

    async def verify(self, state, observation):
        self.calls += 1
        return VerificationResult(complete=True)


class ContinuingVerifier:
    async def verify(self, state, observation):
        return VerificationResult(complete=False)


class FakePage:
    def __init__(self) -> None:
        self.expressions = []
        self.url = "https://example.test/"

    async def evaluate(self, expression: str):
        self.expressions.append(expression)


class FakeBrowserContext:
    def __init__(self) -> None:
        self.pages = [FakePage()]
        self.cookies_cleared = False

    async def clear_cookies(self):
        self.cookies_cleared = True


class HarnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_page_load_and_resets_before_run(self):
        reset_calls = []
        actor = FakeActor()

        async def reset():
            reset_calls.append("reset")

        harness = AgentOrchestrator(
            planner=FakePlanner([ToolCall(name="navigate", arguments={"url": "https://example.test"})]),
            actor=actor,
            observer=FakeObserver(),
            verifier=FakeVerifier(),
            config=HarnessConfig(
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
            reset_state=reset,
        )

        state = await harness.run("Open the landing page")

        self.assertEqual(state.status, RunStatus.COMPLETED)
        self.assertEqual(reset_calls, ["reset"])
        self.assertEqual(len(actor.calls), 2)
        self.assertEqual(state.steps_taken, 1)

    async def test_stops_before_repeating_identical_action(self):
        call = ToolCall(name="click", arguments={"target": "submit"})
        actor = FakeActor()
        actor.fail_once = False
        harness = AgentOrchestrator(
            planner=FakePlanner([call, call]),
            actor=actor,
            observer=FakeObserver(),
            verifier=ContinuingVerifier(),
            config=HarnessConfig(
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
        )

        state = await harness.run("Submit the form")

        self.assertEqual(state.status, RunStatus.LOOP_DETECTED)
        self.assertEqual(state.steps_taken, 1)
        self.assertEqual(state.stop_reason, "repeated identical action")

    async def test_stops_when_token_budget_is_reached(self):
        harness = AgentOrchestrator(
            planner=FakePlanner([ToolCall(name="click", tokens_used=5)]),
            actor=FakeActor(),
            observer=FakeObserver(),
            verifier=FakeVerifier(),
            config=HarnessConfig(
                max_tokens=5,
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
        )

        state = await harness.run("Click once")

        self.assertEqual(state.status, RunStatus.TOKEN_BUDGET_EXHAUSTED)
        self.assertEqual(state.steps_taken, 0)

    async def test_does_not_call_verifier_after_action_reaches_token_budget(self):
        verifier = FakeVerifier()
        harness = AgentOrchestrator(
            planner=FakePlanner([ToolCall(name="click")]),
            actor=TokenActor(),
            observer=FakeObserver(),
            verifier=verifier,
            config=HarnessConfig(
                max_tokens=5,
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
        )

        state = await harness.run("Click once")

        self.assertEqual(state.status, RunStatus.TOKEN_BUDGET_EXHAUSTED)
        self.assertEqual(verifier.calls, 0)

    async def test_stops_when_action_reaches_cost_budget(self):
        verifier = FakeVerifier()
        harness = AgentOrchestrator(
            planner=FakePlanner([ToolCall(name="click")]),
            actor=CostActor(),
            observer=FakeObserver(),
            verifier=verifier,
            config=HarnessConfig(
                max_cost_usd=0.1,
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
        )

        state = await harness.run("Click once")

        self.assertEqual(state.status, RunStatus.COST_BUDGET_EXHAUSTED)
        self.assertEqual(verifier.calls, 0)

    async def test_stops_at_step_budget(self):
        planner = FakePlanner(
            [
                ToolCall(name="click", arguments={"target": "one"}),
                ToolCall(name="click", arguments={"target": "two"}),
            ]
        )
        harness = AgentOrchestrator(
            planner=planner,
            actor=TokenActor(),
            observer=FakeObserver(),
            verifier=ContinuingVerifier(),
            config=HarnessConfig(
                max_steps=1,
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
        )

        state = await harness.run("Click twice")

        self.assertEqual(state.status, RunStatus.STEP_BUDGET_EXHAUSTED)
        self.assertEqual(state.steps_taken, 1)
        self.assertEqual(planner.index, 1)

    async def test_retries_llm_timeout(self):
        planner = FlakyPlanner([ToolCall(name="navigate")])
        harness = AgentOrchestrator(
            planner=planner,
            actor=FakeActor(),
            observer=FakeObserver(),
            verifier=FakeVerifier(),
            config=HarnessConfig(
                retry_initial_delay_seconds=0,
                retry_max_delay_seconds=0,
            ),
        )

        state = await harness.run("Open the landing page")

        self.assertEqual(state.status, RunStatus.COMPLETED)
        self.assertEqual(planner.index, 2)

    async def test_reset_browser_state_clears_cookies_and_open_page_storage(self):
        context = FakeBrowserContext()

        await reset_browser_state(context)

        self.assertTrue(context.cookies_cleared)
        self.assertIn("localStorage.clear()", context.pages[0].expressions[0])
        self.assertIn("sessionStorage.clear()", context.pages[0].expressions[0])


if __name__ == "__main__":
    unittest.main()
