import json
from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class BugReport(BaseModel):
    bug_title: str
    feature: str
    page_url: str
    severity: Literal["low", "medium", "high", "critical"]
    steps: List[str] = Field(min_length=1)
    expected: str
    actual: str
    evidence: List[str] = Field(min_length=1)  # evidence illana bug reject
    is_duplicate: bool = False
    matched_bug: Optional[str] = None


class AgentOutput(BaseModel):
    bugs: List[BugReport] = []


def parse_agent_output(raw: str) -> AgentOutput:
    """LLM output-ah validate pannum. Schema/evidence thappa irundha error."""
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:]
    return AgentOutput.model_validate(json.loads(raw))
