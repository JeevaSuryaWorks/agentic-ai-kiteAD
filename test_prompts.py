import json
from pydantic import ValidationError
from src.schemas.bug_report import parse_agent_output
from src.prompts import render
from src.prompts.planner import PLANNER_PROMPT
from src.prompts.personas import PERSONAS

good = {"bugs": [{
    "bug_title": "Login accepts empty password", "feature": "login", "page_url": "/login",
    "severity": "high", "steps": ["Open /login", "Leave password empty", "Click Submit"],
    "expected": "Error shown", "actual": "User logged in",
    "evidence": ["DOM after submit shows /dashboard"],
}]}
bad = json.loads(json.dumps(good))
bad["bugs"][0]["evidence"] = []   # evidence illama = invented bug

print("GOOD:", len(parse_agent_output(json.dumps(good)).bugs), "bug accepted")
try:
    parse_agent_output(json.dumps(bad))
except ValidationError:
    print("BAD : rejected (no evidence) - grounded rule works")

print(render(PLANNER_PROMPT, context="Login needs email+password", page_url="/login")[:200])
print("Personas:", list(PERSONAS))
