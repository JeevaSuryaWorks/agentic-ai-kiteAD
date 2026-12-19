"""DOM and agent-context engineering utilities."""

from src.context.budget import estimate_tokens, fit_observation, rolling_history
from src.context.dom import sanitize_html

__all__ = ["estimate_tokens", "fit_observation", "rolling_history", "sanitize_html"]
