"""Playwright browser adapter with bounded observations and safe action validation."""

from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError
from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from src.context.dom import sanitize_html
from src.harness.models import ActionResult, ToolCall
from src.harness.retry import PageLoadError


class NavigateArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: HttpUrl


class ElementArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    element_id: str = Field(pattern=r"^e[0-9]+$")


class FillArguments(ElementArguments):
    text: str


class PressArguments(ElementArguments):
    key: str = Field(min_length=1, max_length=40)


class SelectArguments(ElementArguments):
    value: str


class ScrollArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: int = Field(ge=-2000, le=2000)


class WaitArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    milliseconds: int = Field(ge=0, le=5000)


class BrowserSession:
    """Owns a real Chromium context, allowlisted interactions, and transient telemetry."""

    def __init__(
        self,
        *,
        headless: bool = True,
        allowed_hosts: tuple[str, ...] = (),
        allow_mutating_actions: bool = False,
        navigation_timeout_ms: int = 30_000,
        action_timeout_ms: int = 8_000,
        max_observation_chars: int = 12_000,
        max_elements: int = 80,
        screenshot_dir: str | Path = "reports/screenshots",
        executable_path: str | None = None,
    ) -> None:
        self.headless = headless
        self.allowed_hosts = tuple(host.lower().strip() for host in allowed_hosts if host.strip())
        self.allow_mutating_actions = allow_mutating_actions
        self.navigation_timeout_ms = navigation_timeout_ms
        self.action_timeout_ms = action_timeout_ms
        self.max_observation_chars = max_observation_chars
        self.max_elements = max_elements
        self.screenshot_dir = Path(screenshot_dir)
        self.executable_path = executable_path
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self._origin: tuple[str, str, int | None] | None = None
        self._elements: dict[str, dict[str, Any]] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=100)

    async def start(self) -> None:
        if self.playwright is not None:
            raise RuntimeError("BrowserSession is already started.")
        self.playwright = await async_playwright().start()
        initialized = False
        try:
            self.browser = await self.playwright.chromium.launch(
                headless=self.headless,
                executable_path=self.executable_path,
            )
            self.context = await self.browser.new_context()
            self.context.set_default_timeout(self.action_timeout_ms)
            self.page = await self.context.new_page()
            self._bind_page_events(self.page)
            initialized = True
        finally:
            if not initialized:
                if self.browser is not None:
                    await self.browser.close()
                    self.browser = None
                await self.playwright.stop()
                self.playwright = None

    async def close(self) -> None:
        if self.browser is not None:
            await self.browser.close()
        if self.playwright is not None:
            await self.playwright.stop()
        self.page = None
        self.context = None
        self.browser = None
        self.playwright = None

    async def reset(self) -> None:
        if self.context is None:
            raise RuntimeError("BrowserSession.start() must be called before reset().")
        await self.context.clear_cookies()
        for page in self.context.pages:
            if page.url.startswith(("http://", "https://")):
                await page.evaluate(
                    "() => { window.localStorage.clear(); window.sessionStorage.clear(); }"
                )
        self._elements.clear()
        self._events.clear()
        if self.page is not None and self.page.url != "about:blank":
            await self.page.goto("about:blank")

    async def navigate(self, url: str) -> ActionResult:
        page = self._require_page()
        normalized = self._validate_url(url)
        try:
            response = await page.goto(
                normalized,
                wait_until="domcontentloaded",
                timeout=self.navigation_timeout_ms,
            )
            await page.wait_for_load_state("domcontentloaded", timeout=self.navigation_timeout_ms)
        except PlaywrightTimeoutError as exc:
            raise PageLoadError("The page did not finish loading before the timeout.") from exc
        except PlaywrightError as exc:
            raise PageLoadError("The browser could not load the requested page.") from exc
        return ActionResult(
            success=True,
            output={
                "url": _safe_url(page.url),
                "http_status": response.status if response is not None else None,
            },
        )

    async def act(self, call: ToolCall) -> ActionResult:
        if call.name == "navigate":
            args = self._validate_arguments(NavigateArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            return await self.navigate(str(args.url))

        page = self._require_page()
        if call.name == "click":
            args = self._validate_arguments(ElementArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            if not self.allow_mutating_actions:
                return ActionResult(
                    success=False,
                    error="Click is disabled; explicitly set ALLOW_MUTATING_ACTIONS=true for a disposable authorized test target.",
                )
            element = self._element(args.element_id)
            if element is None:
                return ActionResult(success=False, error="The element id is stale or unknown.")
            locator = page.locator(f'[data-agent-ref="{args.element_id}"]')
            href = await locator.get_attribute("href")
            if href:
                self._validate_url(urljoin(page.url, href))
            return await self._execute_element_action(
                args.element_id,
                lambda: locator.click(timeout=self.action_timeout_ms),
                "click",
            )

        if call.name == "fill":
            args = self._validate_arguments(FillArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            element = self._element(args.element_id)
            if element is None:
                return ActionResult(success=False, error="The element id is stale or unknown.")
            if element["tag"] not in {"input", "textarea"}:
                return ActionResult(success=False, error="Fill is supported only for text inputs and textareas.")
            if element["type"] in {"password", "hidden", "file"}:
                return ActionResult(success=False, error="Filling sensitive or file inputs is disabled.")
            locator = page.locator(f'[data-agent-ref="{args.element_id}"]')
            return await self._execute_element_action(
                args.element_id,
                lambda: locator.fill(args.text, timeout=self.action_timeout_ms),
                "fill",
            )

        if call.name in {"check", "uncheck"}:
            args = self._validate_arguments(ElementArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            element = self._element(args.element_id)
            if element is None:
                return ActionResult(success=False, error="The element id is stale or unknown.")
            if element["tag"] != "input" or element["type"] not in {"checkbox", "radio"}:
                return ActionResult(
                    success=False,
                    error=f"{call.name} requires a checkbox or radio input.",
                )
            locator = page.locator(f'[data-agent-ref="{args.element_id}"]')
            operation = locator.check if call.name == "check" else locator.uncheck
            return await self._execute_element_action(
                args.element_id,
                lambda: operation(timeout=self.action_timeout_ms),
                call.name,
            )

        if call.name == "press":
            args = self._validate_arguments(PressArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            if args.key.lower() in {"enter", "numpadenter"} and not self.allow_mutating_actions:
                return ActionResult(
                    success=False,
                    error="Enter is disabled because it may submit a form; explicitly enable mutating actions for an authorized target.",
                )
            if self._element(args.element_id) is None:
                return ActionResult(success=False, error="The element id is stale or unknown.")
            locator = page.locator(f'[data-agent-ref="{args.element_id}"]')
            result = await self._execute_element_action(
                args.element_id,
                lambda: locator.press(args.key, timeout=self.action_timeout_ms),
                "press",
            )
            self._elements.clear()
            return result

        if call.name == "select_option":
            args = self._validate_arguments(SelectArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            element = self._element(args.element_id)
            if element is None:
                return ActionResult(success=False, error="The element id is stale or unknown.")
            if element["tag"] != "select":
                return ActionResult(success=False, error="select_option requires a select element.")
            locator = page.locator(f'[data-agent-ref="{args.element_id}"]')
            return await self._execute_element_action(
                args.element_id,
                lambda: locator.select_option(args.value, timeout=self.action_timeout_ms),
                "select_option",
            )

        if call.name == "scroll":
            args = self._validate_arguments(ScrollArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            await page.evaluate("(amount) => window.scrollBy(0, amount)", args.amount)
            self._elements.clear()
            return ActionResult(success=True, output={"scrolled_by": args.amount})

        if call.name == "wait":
            args = self._validate_arguments(WaitArguments, call.arguments)
            if isinstance(args, ActionResult):
                return args
            await page.wait_for_timeout(args.milliseconds)
            self._elements.clear()
            return ActionResult(success=True, output={"waited_ms": args.milliseconds})

        return ActionResult(success=False, error=f"Unsupported browser action: {call.name}")

    async def observe(self) -> dict[str, Any]:
        page = self._require_page()
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=self.navigation_timeout_ms)
            title = await page.title()
            text = await page.locator("body").inner_text(timeout=self.action_timeout_ms)
            raw_html = await page.locator("body").evaluate(
                "(body) => body.innerHTML.slice(0, 100000)"
            )
            elements = await page.evaluate(
                """(limit) => {
                    const visible = (el) => {
                        const rect = el.getBoundingClientRect();
                        const style = window.getComputedStyle(el);
                        return rect.width > 0 && rect.height > 0 &&
                            style.visibility !== "hidden" && style.display !== "none";
                    };
                    return Array.from(document.querySelectorAll(
                        'a[href],button,input:not([type="password"]):not([type="hidden"]),textarea,select,[role="button"],[role="link"]'
                    )).filter(visible).slice(0, limit).map((el, index) => {
                        const id = `e${index}`;
                        el.setAttribute("data-agent-ref", id);
                        const labels = el.labels ? Array.from(el.labels).map(label => label.innerText).join(" ") : "";
                        return {
                            id,
                            tag: el.tagName.toLowerCase(),
                            role: el.getAttribute("role") || "",
                            type: (el.getAttribute("type") || "").toLowerCase(),
                            text: (el.innerText || el.getAttribute("aria-label") || "").trim().slice(0, 180),
                            label: labels.trim().slice(0, 180),
                            placeholder: (el.getAttribute("placeholder") || "").slice(0, 120),
                            disabled: Boolean(el.disabled)
                        };
                    });
                }""",
                self.max_elements,
            )
        except PlaywrightTimeoutError as exc:
            raise PageLoadError("The page was not ready for observation before the timeout.") from exc

        self._elements = {item["id"]: item for item in elements}
        bounded_text = text[: self.max_observation_chars]
        return {
            "url": _safe_url(page.url),
            "title": title[:300],
            "text": bounded_text,
            "text_truncated": len(text) > len(bounded_text),
            "sanitized_dom": sanitize_html(raw_html, max_chars=8000),
            "interactive_elements": elements,
            "browser_events": list(self._events)[-40:],
        }

    async def _execute_element_action(
        self,
        element_id: str,
        operation: Any,
        action: str,
    ) -> ActionResult:
        try:
            await operation()
        except PlaywrightError as exc:
            screenshot = await self._failure_screenshot()
            return ActionResult(
                success=False,
                error=f"{action} failed: {exc}",
                output={"screenshot": screenshot} if screenshot else None,
            )
        self._elements.clear()
        return ActionResult(success=True, output={action: element_id})

    async def _failure_screenshot(self) -> str | None:
        if self.page is None:
            return None
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        path = self.screenshot_dir / f"failure-{uuid4().hex}.png"
        try:
            await self.page.screenshot(path=str(path), full_page=True, timeout=5000)
        except PlaywrightError:
            return None
        return str(path)

    def _require_page(self) -> Page:
        if self.context is None or self.page is None:
            raise RuntimeError("BrowserSession.start() must be called before browser operations.")
        return self.page

    def _validate_url(self, url: str) -> str:
        if len(url) > 2048:
            raise ValueError("URL exceeds the maximum permitted length.")
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Only absolute HTTP(S) URLs are allowed.")
        if parsed.username or parsed.password:
            raise ValueError("URLs containing embedded credentials are not allowed.")
        host = parsed.hostname.lower()
        if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Plain HTTP is allowed only for local test targets.")
        if self.allowed_hosts:
            allowed = host in self.allowed_hosts
        elif self._origin is None:
            allowed = True
        else:
            allowed = self._origin[1] == host
        if not allowed:
            raise ValueError(f"Navigation to host {host!r} is not allowed.")
        if self._origin is None:
            self._origin = (parsed.scheme, host, parsed.port)
        elif not self.allowed_hosts and self._origin != (parsed.scheme, host, parsed.port):
            raise ValueError("Cross-origin navigation is disabled for this browser session.")
        return url

    def _bind_page_events(self, page: Page) -> None:
        page.on(
            "console",
            lambda message: self._record_event("console_error", message=message.text[:500])
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: self._record_event("page_error", message=str(error)[:500]))
        page.on(
            "requestfailed",
            lambda request: self._record_event(
                "request_failed",
                url=_safe_url(request.url),
                method=request.method,
                failure=(request.failure or "request failed")[:300],
            ),
        )
        page.on(
            "response",
            lambda response: self._record_event(
                "http_error",
                url=_safe_url(response.url),
                method=response.request.method,
                status=response.status,
            )
            if response.status >= 400
            else None,
        )

    def _record_event(self, event_type: str, **data: Any) -> None:
        self._events.append({"type": event_type, **data})

    def _element(self, element_id: str) -> dict[str, Any] | None:
        return self._elements.get(element_id)

    @staticmethod
    def _validate_arguments(model: type[BaseModel], arguments: dict[str, Any]) -> Any:
        try:
            return model.model_validate(arguments)
        except ValidationError as exc:
            return ActionResult(success=False, error=f"Invalid action arguments: {exc}")


def _safe_url(url: str) -> str:
    parsed = urlsplit(url)
    return parsed._replace(query="", fragment="").geturl()
