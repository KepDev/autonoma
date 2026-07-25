"""Intent-based, fact-grounded test generation.

Instead of transcribing the agent's exploratory steps (which a tiny model plans
unreliably), we (1) parse the goal into structured intent deterministically and
(2) map each field onto the REAL form elements captured from the page. Selectors
therefore come from the live DOM, never invented — so the generated Playwright
test is correct by construction, fast, and reliable without a strong model.
"""
from __future__ import annotations

import re

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_CSS_START = ("#", ".", "[")
_STOP = {"and", "with", "is", "the", "a", "then", "in", "into", "to"}


def _clean_val(v: str) -> str:
    return (v or "").strip().strip(".,;:").strip("'\"").strip()


def parse_intent(goal: str) -> dict:
    """Parse a natural-language goal into {url, fields:[{name,value}], expect}."""
    g = goal or ""
    url_m = _URL_RE.search(g)
    url = url_m.group(0).rstrip(".,;:!?)]}'\"") if url_m else None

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

    # explicit "type X in Y" / "type X into Y"
    for val, fld in re.findall(r"type\s+(.+?)\s+in(?:to)?\s+([#.\[\w][\w\-\[\]=\"'.#]*)", g, re.I):
        add(fld, val)
    # "fill Y with X"
    for fld, val in re.findall(r"fill\s+([#.\[\w][\w\-\[\]=\"'.#]*)\s+with\s+([^\s,]+)", g, re.I):
        add(fld, val)
    # username / user / email (NOT 'login' — it collides with URLs like /login)
    uv = first_value(r"\b(?:username|user|email)\s+(?:is\s+|=\s*)?([^\s,]+)")
    if uv:
        add("username", uv)
    # password / pass
    pv = first_value(r"\b(?:password|pass|pwd)\s+(?:is\s+|=\s*)?([^\s,]+)")
    if pv:
        add("password", pv)

    # expected success text: quoted string, else after verify/contains
    expect = None
    q = re.search(r"['\"]([^'\"]{3,})['\"]", g)
    if q:
        expect = q.group(1).strip()
    else:
        m = re.search(r"(?:verify|check|contains|see|shows?)\s+(?:the\s+page\s+contains\s+)?(.+)$", g, re.I)
        if m:
            expect = _clean_val(m.group(1))[:80] or None

    return {"url": url, "fields": fields, "expect": expect}


def select_selector(field_name: str, inputs: list[dict]) -> str | None:
    """Pick the real page input matching a field name. Returns a css selector."""
    fn = (field_name or "").strip()
    if fn.startswith(_CSS_START):
        return fn  # already an explicit selector from the goal
    key = fn.lower()
    pw = any(k in key for k in ("password", "pass", "pwd"))
    userish = any(k in key for k in ("user", "email", "login", "name"))

    def stable(inp: dict) -> str | None:
        for attr, fmt in (("id", "#{}"), ("data-testid", '[data-testid="{}"]'), ("name", '[name="{}"]')):
            if inp.get(attr):
                return fmt.format(inp[attr])
        return None

    if pw:
        for inp in inputs:
            if inp.get("type") == "password":
                return stable(inp)
    for inp in inputs:
        hay = " ".join(str(inp.get(a, "")) for a in ("id", "name", "label", "placeholder")).lower()
        if key and key in hay:
            return stable(inp)
    if userish:
        for inp in inputs:
            if inp.get("type") not in ("password", "hidden", "submit", "checkbox", "radio"):
                return stable(inp)
    return None


def build_steps(goal: str, facts: dict) -> list[dict] | None:
    """Build a clean, ordered step list from intent + page facts, or None if the
    goal isn't a form-fill pattern this generator handles."""
    intent = parse_intent(goal)
    inputs = facts.get("inputs", [])
    if not intent["fields"]:
        return None
    steps: list[dict] = []
    if intent["url"]:
        steps.append({"action": "navigate", "detail": intent["url"]})
    filled = 0
    for f in intent["fields"]:
        sel = select_selector(f["name"], inputs)
        if sel:
            steps.append({"action": "type", "detail": f"{sel} = {f['value']}"})
            filled += 1
    if filled == 0:
        return None
    submit = facts.get("submit")
    if submit:
        steps.append({"action": "click", "detail": submit})
    if intent["expect"]:
        steps.append({"action": "assert", "detail": f"body contains '{intent['expect']}'"})
    return steps
