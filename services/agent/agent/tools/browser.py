"""Computer Use — browser tool (Playwright).

Grounding is DOM/accessibility-first (reliable, cheap). A vision fallback
(screenshot -> vision model -> coordinates) is planned for cases the DOM can't
express (canvas, non-semantic apps). Playwright records video for replay.
"""
from __future__ import annotations

from playwright.async_api import Browser, Page, async_playwright


class BrowserTool:
    def __init__(self) -> None:
        self._pw = None
        self._browser: Browser | None = None
        self.page: Page | None = None

    async def start(self, headless: bool = True) -> None:
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=headless)
        self.page = await self._browser.new_page()

    async def navigate(self, url: str) -> str:
        assert self.page
        await self.page.goto(url, wait_until="domcontentloaded")
        return f"navigated to {self.page.url}"

    async def click(self, selector: str) -> str:
        assert self.page
        await self.page.click(selector, timeout=10_000)
        return f"clicked {selector}"

    async def type_text(self, selector: str, text: str) -> str:
        assert self.page
        await self.page.fill(selector, text)
        return f"typed into {selector}"

    async def read(self) -> str:
        """Return a compact text snapshot of the page for the LLM to reason on."""
        assert self.page
        title = await self.page.title()
        body = await self.page.inner_text("body")
        return f"title={title}\n{body[:2000]}"

    async def screenshot(self, path: str) -> str:
        assert self.page
        await self.page.screenshot(path=path, full_page=True)
        return path

    async def stop(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()
