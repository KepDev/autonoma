"""Computer Use — browser tool (Playwright).

Grounding is DOM/accessibility-first (reliable, cheap). Records a video of the
whole session and per-step screenshots for replay/evidence. A vision fallback
(screenshot -> vision model -> coordinates) is planned for cases the DOM can't
express (canvas, non-semantic apps).
"""
from __future__ import annotations

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from autonoma.safety import BlockedURL, check_url


def _compact_ax(node: dict | None, out: list[str], limit: int = 40) -> None:
    """Flatten an accessibility tree into 'role: name' lines the LLM can ground on."""
    if node is None or len(out) >= limit:
        return
    role, name = node.get("role"), (node.get("name") or "").strip()
    if role in {"button", "link", "textbox", "checkbox", "combobox", "heading",
                "menuitem", "tab", "searchbox"} and name:
        out.append(f"{role}: {name}")
    for child in node.get("children", []):
        _compact_ax(child, out, limit)


class BrowserTool:
    def __init__(self) -> None:
        self._pw = None
        self._browser: Browser | None = None
        self._ctx: BrowserContext | None = None
        self.page: Page | None = None
        self.video_path: str | None = None
        self.issues: list[dict] = []

    async def start(self, headless: bool = True, video_dir: str | None = None) -> None:
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=headless)
        self._ctx = await self._browser.new_context(
            record_video_dir=video_dir if video_dir else None,
            viewport={"width": 1280, "height": 800},
        )
        self.page = await self._ctx.new_page()
        self.issues: list[dict] = []
        await self._ctx.route("**/*", self._guard)
        self.page.on("console", self._on_console)
        self.page.on("pageerror", lambda e: self._record("js_exception", str(e)))
        self.page.on("requestfailed", self._on_request_failed)
        self.page.on("response", self._on_response)

    async def _guard(self, route) -> None:
        """Block document navigations (incl. redirects/iframes) to forbidden URLs."""
        if route.request.resource_type == "document":
            try:
                check_url(route.request.url)
            except BlockedURL as exc:
                self._record("blocked_navigation", str(exc))
                await route.abort("blockedbyclient")
                return
        await route.continue_()

    def _record(self, kind: str, message: str, severity: str | None = None) -> None:
        key = (kind, message[:200])
        if not any((i["type"], i["message"][:200]) == key for i in self.issues) and len(self.issues) < 50:
            issue = {"type": kind, "message": message[:300]}
            if severity:
                issue["severity"] = severity
            self.issues.append(issue)

    # axe impact -> finding severity. Accessibility never reaches "high" so it
    # doesn't fail CI builds by default (--fail-on high); raise it with --fail-on medium.
    _A11Y_SEVERITY = {"critical": "medium", "serious": "medium", "moderate": "low", "minor": "low"}

    async def audit_a11y(self) -> int:
        """Run axe-core on the current page (offline, no LLM). Returns violation count."""
        assert self.page
        if not self.page.url.startswith(("http://", "https://")):
            return 0
        from axe_playwright_python.async_playwright import Axe
        try:
            results = await Axe().run(self.page)
        except Exception:  # noqa: BLE001  an audit failure must never fail the run
            return 0
        for v in results.response.get("violations", []):
            n = len(v.get("nodes", []))
            self._record("accessibility",
                         f"{v['id']}: {v['help']} ({n} element{'s' if n != 1 else ''}) {v.get('helpUrl', '')}",
                         self._A11Y_SEVERITY.get(v.get("impact") or "", "low"))
        return len(results.response.get("violations", []))

    def _on_console(self, msg) -> None:
        if msg.type == "error":
            self._record("console_error", msg.text)

    def _on_request_failed(self, req) -> None:
        failure = req.failure or ""
        if "ERR_ABORTED" not in failure and "blockedbyclient" not in failure:
            self._record("request_failed", f"{req.method} {req.url} - {failure}")

    def _on_response(self, resp) -> None:
        if resp.status >= 400:
            self._record("http_error", f"{resp.status} {resp.request.method} {resp.url}")

    async def navigate(self, url: str) -> str:
        assert self.page
        check_url(url)
        await self.page.goto(url, wait_until="domcontentloaded")
        await self.page.wait_for_timeout(1500)  # let the page paint (nicer video)
        return f"navigated to {self.page.url}"

    async def _stable_selector(self, loc):
        """Read a deterministic selector (#id, [data-testid], [name]) from the
        element a fuzzy locator resolved to, so the GENERATED test uses an exact
        locator guaranteed to match (we just interacted with that element)."""
        try:
            el = loc.first
            for attr, fmt in (("id", "#{}"), ("data-testid", '[data-testid="{}"]'),
                              ("name", '[name="{}"]')):
                v = await el.get_attribute(attr)
                if v:
                    return fmt.format(v)
        except Exception:  # noqa: BLE001
            pass
        return None

    async def click(self, target: str) -> str:
        """Click `target`, resolving imperfect selectors from a small model.
        Returns the selector that actually worked so the generated test uses a
        valid one (keeps agent run and generated test in sync)."""
        assert self.page
        tl = (target or "").lower()
        submit_intent = any(k in tl for k in ("submit", "login", "log in", "sign in",
                                              "connexion", "valider", "envoyer", "go"))
        submit_tries = [("css", 'button[type="submit"]'), ("css", 'input[type="submit"]'),
                        ("css", '[type="submit"]'), ("role", "button")]
        if submit_intent:
            # A tiny model's #login/#go/#submit guesses often hit non-button
            # elements (e.g. the <form id="login">, which "clicks" but never
            # submits). Try the real submit control FIRST, guessed target after.
            tries: list[tuple[str, str]] = submit_tries + [("css", target), ("text", target)]
        else:
            tries = [("css", target), ("text", target)]
        last: Exception | None = None
        for kind, val in tries:
            try:
                if kind == "css":
                    await self.page.click(val, timeout=8_000)
                    resolved = val
                elif kind == "text":
                    loc = self.page.get_by_text(val, exact=False).first
                    await loc.click(timeout=6_000)
                    resolved = await self._stable_selector(loc) or ("text=" + val)
                else:  # role
                    loc = self.page.get_by_role("button").first
                    await loc.click(timeout=6_000)
                    resolved = await self._stable_selector(loc) or "role=button"
                try:
                    await self.page.wait_for_load_state("domcontentloaded", timeout=8_000)
                except Exception:
                    pass
                await self.page.wait_for_timeout(700)
                return resolved
            except Exception as e:  # noqa: BLE001
                last = e
        raise last if last is not None else RuntimeError("click failed: no candidate matched")

    async def type_text(self, target: str, text: str) -> str:
        """Fill a field, resolving imperfect targets. Returns the locator that
        worked (a css selector, or 'label=/placeholder=/role=<name>')."""
        assert self.page
        try:
            await self.page.fill(target, text, timeout=5_000)
            return target
        except Exception:
            pass
        candidates = (
            ("label", self.page.get_by_label(target, exact=False)),
            ("placeholder", self.page.get_by_placeholder(target, exact=False)),
            ("role", self.page.get_by_role("textbox", name=target)),
        )
        for kind, loc in candidates:
            try:
                await loc.first.fill(text, timeout=4_000)
                return await self._stable_selector(loc) or (kind + "=" + target)
            except Exception:
                continue
        raise RuntimeError("type failed: no field matched " + repr(target))

    async def read(self) -> str:
        """Compact text + accessibility snapshot for the LLM to reason on."""
        assert self.page
        title = await self.page.title()
        await self.page.wait_for_timeout(400)
        body = await self.page.inner_text("body")
        ax_lines: list[str] = []
        try:
            _compact_ax(await self.page.accessibility.snapshot(), ax_lines)
        except Exception:
            pass
        ax = "\n".join(ax_lines)
        return f"title={title}\n[ACCESSIBILITY]\n{ax}\n[TEXT]\n{body[:1500]}"

    def _field_locator(self, target: str):
        """Return a Playwright locator for a css selector or a descriptive phrase
        (label / placeholder / role / text) — for live per-page grounding."""
        assert self.page
        if target.startswith(("#", ".", "[")):
            return self.page.locator(target)
        for cand in (self.page.get_by_label(target, exact=False),
                     self.page.get_by_placeholder(target, exact=False),
                     self.page.get_by_role("textbox", name=target),
                     self.page.get_by_text(target, exact=False)):
            return cand  # first candidate; caller falls back on failure
        return self.page.locator(target)

    async def _resolve_field(self, target: str):
        """Try css then descriptive candidates; return (locator, stable_selector)."""
        assert self.page
        if target.startswith(("#", ".", "[")):
            loc = self.page.locator(target)
            return loc, (await self._stable_selector(loc)) or target
        for cand in (self.page.get_by_label(target, exact=False),
                     self.page.get_by_placeholder(target, exact=False),
                     self.page.get_by_role("combobox", name=target),
                     self.page.get_by_role("textbox", name=target)):
            try:
                if await cand.count() > 0:
                    return cand.first, (await self._stable_selector(cand.first)) or target
            except Exception:
                continue
        loc = self.page.locator(target)
        return loc, target

    async def select_option(self, target: str, option: str) -> str:
        assert self.page
        loc, resolved = await self._resolve_field(target)
        try:
            await loc.select_option(label=option)
        except Exception:
            await loc.select_option(option)  # by value/text
        return resolved

    async def check(self, target: str, value: bool = True) -> str:
        assert self.page
        loc = self.page.locator(target) if target.startswith(("#", ".", "[")) else self.page.get_by_label(target, exact=False)
        try:
            await (loc.first.check() if value else loc.first.uncheck())
            return await self._stable_selector(loc) or target
        except Exception:
            loc2 = self.page.get_by_text(target, exact=False).first
            await (loc2.check() if value else loc2.uncheck())
            return "text=" + target

    async def set_files(self, target: str, filepath: str) -> str:
        assert self.page
        loc, resolved = await self._resolve_field(target)
        await loc.set_input_files(filepath)
        return resolved

    async def press(self, key: str) -> str:
        assert self.page
        await self.page.keyboard.press(key or "Enter")
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=6_000)
        except Exception:
            pass
        await self.page.wait_for_timeout(500)
        return key

    async def current_url(self) -> str:
        assert self.page
        return self.page.url

    async def title(self) -> str:
        assert self.page
        return await self.page.title()

    async def element_state(self, target: str) -> dict:
        """Return {visible, enabled, checked} for a css/text target."""
        assert self.page
        loc = self.page.locator(target) if target.startswith(("#", ".", "[")) else self.page.get_by_text(target, exact=False)
        loc = loc.first
        out = {"visible": False, "enabled": False, "checked": None, "count": 0}
        try:
            out["count"] = await loc.count()
            out["visible"] = await loc.is_visible()
            out["enabled"] = await loc.is_enabled()
            try:
                out["checked"] = await loc.is_checked()
            except Exception:
                out["checked"] = None
        except Exception:
            pass
        return out

    async def page_facts(self) -> dict:
        """Capture the page's real form structure for fact-grounded generation:
        inputs (id/name/type/label/placeholder) and the best submit control."""
        assert self.page
        try:
            inputs = await self.page.eval_on_selector_all(
                "input, textarea, select",
                "els => els.map(e => ({"
                " id: e.id || '', name: e.name || '',"
                " type: (e.getAttribute('type') || e.tagName.toLowerCase()),"
                " placeholder: e.placeholder || '',"
                " label: (e.labels && e.labels[0] ? e.labels[0].innerText : '')"
                "        || e.getAttribute('aria-label') || '' }))")
        except Exception:  # noqa: BLE001
            inputs = []
        submit = None
        for sel in ('button[type="submit"]', 'input[type="submit"]', '[type="submit"]'):
            try:
                if await self.page.locator(sel).count() > 0:
                    submit = 'button[type="submit"]' if sel.startswith("button") else sel
                    break
            except Exception:  # noqa: BLE001
                continue
        if submit is None:
            try:
                if await self.page.get_by_role("button").count() > 0:
                    submit = 'button[type="submit"]'
            except Exception:  # noqa: BLE001
                pass
        return {"inputs": inputs, "submit": submit}

    async def full_text(self) -> str:
        """Full visible text (title + body) for deterministic assertions."""
        assert self.page
        title = await self.page.title()
        try:
            body = await self.page.inner_text("body")
        except Exception:
            body = ""
        return title + chr(10) + body

    async def screenshot(self, path: str) -> str:
        assert self.page
        await self.page.screenshot(path=path, full_page=False)  # viewport = matches the video + non-blank poster
        return path

    async def stop(self) -> None:
        # Close the context first so Playwright finalizes the video file.
        if self._ctx:
            page = self.page
            await self._ctx.close()
            if page and page.video:
                try:
                    self.video_path = await page.video.path()
                except Exception:
                    self.video_path = None
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()
