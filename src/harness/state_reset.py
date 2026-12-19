"""Browser-session reset hook used before independent test runs."""

from collections.abc import Sequence
from typing import Any, Protocol


class StoragePage(Protocol):
    url: str

    async def evaluate(self, expression: str) -> Any: ...


class BrowserContext(Protocol):
    pages: Sequence[StoragePage]

    async def clear_cookies(self) -> None: ...


async def reset_browser_state(context: BrowserContext) -> None:
    """Clear context cookies and web storage for each currently open page origin."""
    await context.clear_cookies()
    for page in context.pages:
        if page.url.startswith(("http://", "https://")):
            await page.evaluate(
                "() => { window.localStorage.clear(); window.sessionStorage.clear(); }"
            )
