"""Intent-based, fact-grounded test generation (general-purpose).

Rather than transcribing an agent's stumbling live run, we parse the goal into
structured intent deterministically and map each action onto the page's REAL
elements. Selectors come from the live DOM, never invented — so the generated
Playwright test is correct by construction, fast and reliable without a strong
model. Handles: navigate, fill/type fields, login (user/password), search,
click buttons/links by text or selector, and text assertions.
"""
from __future__ import annotations

import re

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_CSS_START = ("#", ".", "[")
_STOP = {"and", "with", "is", "the", "a", "then", "in", "into", "to", "on"}
_PUNCT = ".,;:!?)]}'\""
# a clause boundary: comma, semicolon, ' then ', ' and '
_BOUND = r"(?=\s*,|\s*;|\s+then\b|\s+and\b|\.\s|\.$|$)"


def _clean_val(v: str) -> str:
    # Gentle: keep '!'/'?' (valid in passwords/values); trim sentence punctuation.
    return (v or "").strip().strip(".,;:").strip("'\"").strip()


def _strip_url(u: str) -> str:
    return u.rstrip(_PUNCT)


def parse_intent(goal: str) -> dict:
    """Parse a goal into {url, fields:[{name,value}], search, clicks:[..], expect}."""
    g = goal or ""
    url_m = _URL_RE.search(g)
    url = _strip_url(url_m.group(0)) if url_m else None

    fields: list[dict] = []
    seen: set[str] = set()

    def add(name: str, value: str) -> None:
        name, value = name.strip(), _clean_val(value)
        key = name.lower()
        if name and value and key not in seen:
            seen.add(key)
            fields.append({"name": name, "value": value})

    def first_value(pattern: str) -> str | None:
        for mm in re.finditer(pattern, g, re.I):
            v = _clean_val(mm.group(1))
            if v and v.lower() not in _STOP and not _URL_RE.match(v):
                return v
        return None

    # "type X in Y" / "type X into Y" / "enter X in Y"
    for val, fld in re.findall(r"(?:type|enter|input)\s+(.+?)\s+in(?:to)?\s+([#.\[\w][\w\-\[\]=\"'.#]*)", g, re.I):
        add(fld, val)
    # "fill Y with X" / "fill in Y with X"
    for fld, val in re.findall(r"fill(?:\s+in)?\s+([#.\[\w][\w\-\[\]=\"'.#]*)\s+with\s+([^\s,]+)", g, re.I):
        add(fld, val)
    # username / user / email
    uv = first_value(r"\b(?:username|user|email)\s+(?:is\s+|=\s*)?([^\s,]+)")
    if uv:
        add("username", uv)
    # password / pass
    pv = first_value(r"\b(?:password|pass|pwd)\s+(?:is\s+|=\s*)?([^\s,]+)")
    if pv:
        add("password", pv)

    # search: "search for X" / "search X"
    search = None
    sm = re.search(r"\bsearch\s+(?:for\s+)?(.+?)" + _BOUND, g, re.I)
    if sm:
        search = _clean_val(sm.group(1)) or None

    # explicit clicks: "click X" / "press X" / "tap X" (strip 'the', trailing button/link)
    clicks: list[str] = []
    for m in re.finditer(r"\b(?:click|press|tap|hit)\s+(?:on\s+)?(?:the\s+)?(.+?)(?:\s+(?:button|link|icon|tab))?" + _BOUND, g, re.I):
        t = _clean_val(m.group(1))
        if t:
            clicks.append(t)

    # expected text: prefer the assertion clause (verify/contains/...), so a
    # quoted click target like click 'Docs' is not mistaken for the expectation.
    expect = None
    am = re.search(r"(?:verify|check|assert|expect|see|shows?|displays?|contains?)\s+(?:that\s+)?(?:the\s+page\s+(?:contains?|shows?|displays?)\s+)?(.+?)" + _BOUND, g, re.I)
    if am:
        seg = am.group(1).strip()
        qs = re.search(r"['\"]([^'\"]{3,})['\"]", seg)
        expect = (qs.group(1).strip() if qs else _clean_val(seg)[:80]) or None
    if not expect:
        for qm in re.finditer(r"['\"]([^'\"]{3,})['\"]", g):
            cand = qm.group(1).strip()
            if cand not in clicks:  # not a click target
                expect = cand
                break

    return {"url": url, "fields": fields, "search": search, "clicks": clicks, "expect": expect}


def _stable(inp: dict) -> str | None:
    for attr, fmt in (("id", "#{}"), ("data-testid", '[data-testid="{}"]'), ("name", '[name="{}"]')):
        if inp.get(attr):
            return fmt.format(inp[attr])
    return None


def select_selector(field_name: str, inputs: list[dict]) -> str | None:
    """Pick the real page input matching a field name. Returns a css selector."""
    fn = (field_name or "").strip()
    if fn.startswith(_CSS_START):
        return fn
    key = fn.lower()
    pw = any(k in key for k in ("password", "pass", "pwd"))
    userish = any(k in key for k in ("user", "email", "login", "name"))
    if pw:
        for inp in inputs:
            if inp.get("type") == "password":
                return _stable(inp)
    for inp in inputs:
        hay = " ".join(str(inp.get(a, "")) for a in ("id", "name", "label", "placeholder")).lower()
        if key and key in hay:
            return _stable(inp)
    if userish:
        for inp in inputs:
            if inp.get("type") not in ("password", "hidden", "submit", "checkbox", "radio"):
                return _stable(inp)
    return None


def _search_selector(inputs: list[dict]) -> str | None:
    for inp in inputs:
        if inp.get("type") == "search":
            return _stable(inp)
    for inp in inputs:
        hay = " ".join(str(inp.get(a, "")) for a in ("id", "name", "placeholder", "label")).lower()
        if any(k in hay for k in ("search", "query", "q ")) or hay.strip() == "q":
            return _stable(inp)
    return None


def build_steps(goal: str, facts: dict) -> list[dict] | None:
    """Build a clean, ordered step list from intent + page facts, or None if the
    goal has no actionable instruction."""
    intent = parse_intent(goal)
    inputs = facts.get("inputs", [])
    steps: list[dict] = []
    if intent["url"]:
        steps.append({"action": "navigate", "detail": intent["url"]})

    filled = 0
    for f in intent["fields"]:
        sel = select_selector(f["name"], inputs)
        if sel:
            steps.append({"action": "type", "detail": f"{sel} = {f['value']}"})
            filled += 1

    if intent["search"]:
        ssel = _search_selector(inputs)
        if ssel:
            steps.append({"action": "type", "detail": f"{ssel} = {intent['search']}"})
            filled += 1

    for c in intent["clicks"]:
        steps.append({"action": "click", "detail": c})

    # Auto-submit a filled form when no explicit click was requested.
    if filled and not intent["clicks"] and facts.get("submit"):
        steps.append({"action": "click", "detail": facts["submit"]})

    if intent["expect"]:
        steps.append({"action": "assert", "detail": f"body contains '{intent['expect']}'"})

    if not any(s["action"] in ("type", "click", "assert") for s in steps):
        return None
    return steps
