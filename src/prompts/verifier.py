import json
from src.schemas.bug_report import AgentOutput

_VERIFIER_TEMPLATE = """You are the VERIFIER of an autonomous QA agent. You decide which candidate bugs are real.

Candidate bugs from the Explorer:
{candidate_bugs}

Evidence collected (DOM snippets, screenshot paths, console and network logs):
{evidence}

Requirements related to this feature:
{context}

Rules (grounded evidence):
- Confirm a bug ONLY if the evidence directly shows it, and cite that evidence in the "evidence" field.
- If evidence is missing or unclear, or the behaviour matches the requirements, DROP the candidate. Never invent bugs, URLs or steps.
- Steps must be reproducible and taken from the Explorer's real actions.
- Severity: critical = data loss, security or payment; high = core flow broken; medium = feature misbehaves; low = cosmetic.
- Copy is_duplicate and matched_bug from the duplicate-check result if provided.
- If nothing is confirmed, return {"bugs": []}.

Return ONLY valid JSON, no markdown, matching this schema:
{schema}
"""

VERIFIER_PROMPT = _VERIFIER_TEMPLATE.replace(
    "{schema}", json.dumps(AgentOutput.model_json_schema(), indent=2)
)
