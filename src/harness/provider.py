"""Real JSON-mode LLM clients for Gemini and Groq."""

import json
import math
import os
from dataclasses import dataclass
from typing import Any, Literal, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from src.context.budget import fit_observation, rolling_history
from src.harness.models import (
    AgentState,
    BugReport,
    ReplayAssertion,
    ToolCall,
    VerificationResult,
)
from src.rag.store import SQLiteRAGStore
from src.harness.retry import LLMTimeoutError
from src.prompts.roles import PLANNER_PROMPT, VERIFIER_PROMPT

ResponseModel = TypeVar("ResponseModel", bound=BaseModel)


class ProviderConfigurationError(ValueError):
    """Raised when an LLM provider is missing required configuration."""


class ProviderResponseError(RuntimeError):
    """Raised when a provider returns an unusable response."""


class PlannedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal[
        "navigate",
        "click",
        "fill",
        "check",
        "uncheck",
        "press",
        "select_option",
        "scroll",
        "wait",
    ]
    arguments: dict[str, Any] = Field(default_factory=dict)
    expected_result: str = Field(min_length=1)


class VerificationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    complete: bool
    bug_report: BugReport | None = None
    reason: str = Field(min_length=1)
    replay_assertions: list[ReplayAssertion] = Field(default_factory=list)


@dataclass(frozen=True)
class ProviderSettings:
    provider: Literal["gemini", "groq"]
    model: str
    api_key: SecretStr
    input_usd_per_million: float
    output_usd_per_million: float
    timeout_seconds: float = 30.0
    max_output_tokens: int = 1200

    @classmethod
    def from_env(cls) -> "ProviderSettings":
        keys = {
            "gemini": os.getenv("GEMINI_API", "").strip(),
            "groq": os.getenv("GROQ_API", "").strip(),
        }
        provider = os.getenv("LLM_PROVIDER", "").strip().lower()
        if not provider:
            configured = [name for name, value in keys.items() if value]
            if len(configured) != 1:
                raise ProviderConfigurationError(
                    "Set LLM_PROVIDER to gemini or groq when zero or multiple provider keys are configured."
                )
            provider = configured[0]
        if provider == "gemini":
            selected_provider: Literal["gemini", "groq"] = "gemini"
        elif provider == "groq":
            selected_provider = "groq"
        else:
            raise ProviderConfigurationError("LLM_PROVIDER must be gemini or groq.")
        if not keys[selected_provider]:
            raise ProviderConfigurationError(
                f"Set the {selected_provider.upper()}_API credential in the environment."
            )

        model = os.getenv("LLM_MODEL", "").strip()
        if not model:
            raise ProviderConfigurationError(
                "Set LLM_MODEL to a model available for the selected provider."
            )
        return cls(
            provider=selected_provider,
            model=model,
            api_key=SecretStr(keys[selected_provider]),
            input_usd_per_million=_required_cost("LLM_INPUT_USD_PER_MILLION"),
            output_usd_per_million=_required_cost("LLM_OUTPUT_USD_PER_MILLION"),
            timeout_seconds=_positive_float("LLM_TIMEOUT_SECONDS", 30.0),
            max_output_tokens=_positive_int("LLM_MAX_OUTPUT_TOKENS", 1200),
        )


@dataclass(frozen=True)
class ProviderUsage:
    tokens_used: int
    cost_usd: float


class LLMClient:
    """Async LLM client with schema validation and cost accounting."""

    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings
        self._http = httpx.AsyncClient(timeout=settings.timeout_seconds)

    async def close(self) -> None:
        await self._http.aclose()

    async def generate_json(
        self, prompt: str, response_model: type[ResponseModel]
    ) -> tuple[ResponseModel, ProviderUsage]:
        schema = json.dumps(response_model.model_json_schema(), separators=(",", ":"))
        prompt = (
            f"{prompt}\n\nReturn exactly one JSON object matching this schema. "
            f"Do not include markdown fences.\nSchema:\n{schema}"
        )
        try:
            if self.settings.provider == "gemini":
                body = await self._generate_gemini(prompt)
                text, input_tokens, output_tokens = self._parse_gemini(body)
            else:
                body = await self._generate_groq(prompt)
                text, input_tokens, output_tokens = self._parse_groq(body)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError("The LLM provider request timed out.") from exc
        except httpx.NetworkError as exc:
            raise LLMTimeoutError("The LLM provider could not be reached.") from exc

        try:
            result = response_model.model_validate_json(text)
        except (ValidationError, ValueError) as exc:
            raise ProviderResponseError(
                f"The {self.settings.provider} provider returned invalid structured output."
            ) from exc

        tokens_used = input_tokens + output_tokens
        cost_usd = (
            input_tokens * self.settings.input_usd_per_million
            + output_tokens * self.settings.output_usd_per_million
        ) / 1_000_000
        return result, ProviderUsage(tokens_used=tokens_used, cost_usd=cost_usd)

    async def _generate_gemini(self, prompt: str) -> dict[str, Any]:
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{quote(self.settings.model, safe='')}:generateContent"
        )
        response = await self._http.post(
            endpoint,
            headers={"x-goog-api-key": self.settings.api_key.get_secret_value()},
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "maxOutputTokens": self.settings.max_output_tokens,
                },
            },
        )
        return self._checked_response(response)

    async def _generate_groq(self, prompt: str) -> dict[str, Any]:
        response = await self._http.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self.settings.api_key.get_secret_value()}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.settings.model,
                "messages": [
                    {
                        "role": "system",
                        "content": "Return only JSON matching the requested schema.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
                "max_tokens": self.settings.max_output_tokens,
            },
        )
        return self._checked_response(response)

    @staticmethod
    def _checked_response(response: httpx.Response) -> dict[str, Any]:
        if response.status_code in {408, 429} or response.status_code >= 500:
            raise LLMTimeoutError(
                f"The LLM provider returned transient HTTP {response.status_code}."
            )
        if not response.is_success:
            raise ProviderResponseError(
                f"The LLM provider rejected the request with HTTP {response.status_code}."
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderResponseError("The LLM provider returned invalid JSON.") from exc
        if not isinstance(body, dict):
            raise ProviderResponseError("The LLM provider response must be a JSON object.")
        return body

    @staticmethod
    def _parse_gemini(body: dict[str, Any]) -> tuple[str, int, int]:
        try:
            candidate = body["candidates"][0]
            text = "".join(
                part["text"]
                for part in candidate["content"]["parts"]
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
            usage = body["usageMetadata"]
            input_tokens = int(usage["promptTokenCount"])
            output_tokens = int(usage["candidatesTokenCount"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderResponseError(
                "The Gemini response is missing content or token usage."
            ) from exc
        if not text:
            raise ProviderResponseError("The Gemini response contained no generated content.")
        return text, input_tokens, output_tokens

    @staticmethod
    def _parse_groq(body: dict[str, Any]) -> tuple[str, int, int]:
        try:
            text = body["choices"][0]["message"]["content"]
            usage = body["usage"]
            input_tokens = int(usage["prompt_tokens"])
            output_tokens = int(usage["completion_tokens"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderResponseError(
                "The Groq response is missing content or token usage."
            ) from exc
        if not isinstance(text, str) or not text:
            raise ProviderResponseError("The Groq response contained no generated content.")
        return text, input_tokens, output_tokens


class LLMPlanner:
    def __init__(
        self,
        client: LLMClient,
        *,
        rag_store: SQLiteRAGStore | None = None,
        context_tokens: int = 5000,
    ) -> None:
        self.client = client
        self.rag_store = rag_store
        self.context_tokens = context_tokens

    async def plan(self, state: AgentState) -> ToolCall:
        observation = fit_observation(
            state.last_observation,
            max_tokens=self.context_tokens,
        )
        history = rolling_history(
            [
                {
                    "action": call.name,
                    "actual_result": result.error or str(result.output or "Action executed."),
                }
                for call, result in zip(state.action_history, state.action_results)
            ]
        )
        retrieved = []
        if self.rag_store is not None:
            retrieved = [
                {"content": item.content, "metadata": item.metadata}
                for item in self.rag_store.retrieve(
                    f"{state.goal} {observation.get('text', '')[:1200]}",
                    limit=4,
                )
            ]
        prompt = (
            f"{PLANNER_PROMPT}\nGoal: {state.goal}\n"
            f"Current page: {state.current_url}\n"
            f"Action history: {json.dumps(history, ensure_ascii=True)}\n"
            f"Latest observation: {json.dumps(observation, ensure_ascii=True)}\n"
            f"Retrieved product context: {json.dumps(retrieved, ensure_ascii=True)}"
        )
        decision, usage = await self.client.generate_json(prompt, PlannedAction)
        return ToolCall(
            name=decision.name,
            arguments=decision.arguments,
            expected_result=decision.expected_result,
            tokens_used=usage.tokens_used,
            cost_usd=usage.cost_usd,
        )


class LLMVerifier:
    def __init__(self, client: LLMClient, *, rag_store: SQLiteRAGStore | None = None) -> None:
        self.client = client
        self.rag_store = rag_store

    async def verify(
        self, state: AgentState, observation: dict[str, Any]
    ) -> VerificationResult:
        results = [result.model_dump(mode="json") for result in state.action_results[-8:]]
        known_bugs = []
        if self.rag_store is not None:
            known_bugs = [
                {"document_id": item.document_id, "content": item.content, "metadata": item.metadata}
                for item in self.rag_store.retrieve(
                    f"{state.goal} {observation.get('text', '')[:1200]}",
                    limit=5,
                    filters={"kind": "bug_report"},
                )
            ]
        prompt = (
            f"{VERIFIER_PROMPT}\nGoal: {state.goal}\nCurrent URL: {state.current_url}\n"
            f"Recent action results: {json.dumps(results, ensure_ascii=True)}\n"
            f"Current observation: {json.dumps(observation, ensure_ascii=True)}\n"
            f"Related historical bugs: {json.dumps(known_bugs, ensure_ascii=True)}"
        )
        decision, usage = await self.client.generate_json(prompt, VerificationOutput)
        if decision.bug_report is not None and self.rag_store is not None:
            duplicate = self.rag_store.find_duplicate(
                decision.bug_report.title,
                decision.bug_report.actual,
                filters={"kind": "bug_report"},
            )
            if duplicate is not None:
                state.duplicate_bug_match = {
                    "document_id": duplicate.document_id,
                    "similarity": duplicate.score,
                }
        return VerificationResult(
            complete=decision.complete,
            bug_report=decision.bug_report,
            reason=decision.reason,
            replay_assertions=decision.replay_assertions,
            tokens_used=usage.tokens_used,
            cost_usd=usage.cost_usd,
        )


def _required_cost(name: str) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        raise ProviderConfigurationError(
            f"Set {name}; cost budgets require explicit model pricing."
        )
    try:
        value = float(raw)
    except ValueError as exc:
        raise ProviderConfigurationError(f"{name} must be a finite non-negative number.") from exc
    if not math.isfinite(value) or value < 0:
        raise ProviderConfigurationError(f"{name} must be a finite non-negative number.")
    return value


def _positive_float(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ProviderConfigurationError(f"{name} must be a finite positive number.") from exc
    if not math.isfinite(value) or value <= 0:
        raise ProviderConfigurationError(f"{name} must be a finite positive number.")
    return value


def _positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ProviderConfigurationError(f"{name} must be a positive integer.") from exc
    if value < 1:
        raise ProviderConfigurationError(f"{name} must be a positive integer.")
    return value
