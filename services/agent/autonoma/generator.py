"""Deterministic, fact-grounded, ORDERED test generation.

The goal is scanned for action patterns with their positions; steps are emitted
IN ORDER, so sequential flows keep their order. Selectors are grounded on the
page's REAL elements. EN + FR verbs. Rich action set: navigate, type/fill,
select (dropdown), check/uncheck, upload, press key, click, and typed assertions
(text / url / title / visible / hidden / enabled / disabled).
"""
from __future__ import annotations

import re

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_CSS_START = ("#", ".", "[")
_PUNCT = ".,;:!?)]}'\""
_B = r"(?=\s*,|\s*;|\s+then\b|\s+and\b|\s+puis\b|\s+et\b|\.\s|\.$|$)"
_LEAD = re.compile(r"^(?:the|a|an|le|la|les|un|une|that|verify|check|ensure|confirm|see|make\s+sure|v[eé]rifier|voir)\s+", re.I)
_TRAIL = re.compile(r"\s+(?:field|box|input|dropdown|menu|checkbox|option|button|link|"
                    r"champ|case|bouton|lien|liste)$", re.I)
_STOP = {"and", "with", "is", "the", "a", "then", "in", "into", "to", "on", "you", "it", "that"}


def _clean(v: str) -> str:
    return (v or "").strip().strip(".,;:").strip("'\"").strip()


_CSS_TOKEN = re.compile(r"#[\w-]+|\.[\w-]+|\[[^\]]+\]")


def _clean_target(v: str) -> str:
    v = (v or "").strip()
    # a css selector anywhere wins (e.g. 'verify the #save button' -> '#save')
    m = _CSS_TOKEN.search(v)
    if m:
        return m.group(0)
    # a quoted phrase (e.g. the 'I agree' checkbox -> I agree)
    q = re.search(r"['\"]([^'\"]+)['\"]", v)
    if q:
        return q.group(1).strip()
    v = _clean(v)
    prev = None
    while prev != v:
        prev = v
        v = _LEAD.sub("", v)
    v = _TRAIL.sub("", v)
    return v.strip()


def _strip_url(u: str) -> str:
    return u.rstrip(_PUNCT)


def _stable(inp: dict) -> str | None:
    for attr, fmt in (("id", "#{}"), ("data-testid", '[data-testid="{}"]'), ("name", '[name="{}"]')):
        if inp.get(attr):
            return fmt.format(inp[attr])
    return None


def select_selector(field_name: str, inputs: list[dict]) -> str | None:
    """Map a field name/phrase onto the page's real input -> css selector."""
    fn = (field_name or "").strip()
    if fn.startswith(_CSS_START):
        return fn
    key = fn.lower()
    pw = any(k in key for k in ("password", "pass", "pwd", "mot de passe"))
    userish = any(k in key for k in ("user", "email", "login", "name", "identifiant"))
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
        if any(k in hay for k in ("search", "query", "recherche")) or hay.strip() in ("q", "s"):
            return _stable(inp)
    return None


_NAV = r"(?:go(?:\s+to)?|navigate(?:\s+to)?|open|visit|browse|aller(?:\s+(?:sur|[àa]))?|va\s+sur|ouvrir|acc[eé]der\s+[àa])"
_TYPE = r"(?:type|enter|input|fill(?:\s+in)?|saisir|taper|remplir|renseigner)"
_SEL = r"(?:select|choose|pick|choisir|s[eé]lectionner)"
_CLICK = r"(?:click|tap|hit|press|cliquer(?:\s+sur)?|appuyer\s+sur)"
_ASSERT = r"(?:verify|assert|expect|ensure|confirm|check|see|should\s+see|shows?|displays?|contains?|v[eé]rifier|voir|afficher)"

_NOTVAL = r"(?!(?:button|link|field|box|input|icon|tab|checkbox|radio|dropdown|menu|list|page|form|section|label|logged|login|signin|signed|sign|is|are|was|be|been|to|on|in|of|as|at|the|a|an|and|or|est|sur|dans|le|la|les|un|une)s?\b)"


_VERBS = "(?:" + "|".join((_TYPE, _SEL, _CLICK, _ASSERT, _NAV, r"then", r"puis", r"upload", r"check", r"uncheck")) + r")\b"


PATTERNS = [
    (100, "type",   _TYPE + r"\s+(.+?)\s+(?:in|into|dans)\s+(.+?)" + _B),
    # "type alice in Username and secret in Password": a verb-less continuation of a type clause.
    (95,  "type_cont", r"(?:,|\band\b|\bet\b)\s+(?!" + _VERBS + r")('[^']*'|\"[^\"]*\"|[^\s,]+)\s+(?:in|into|dans)\s+(.+?)" + _B),
    (100, "fill",   r"(?:fill(?:\s+in)?|remplir)\s+(.+?)\s+with\s+(.+?)" + _B),
    (100, "select", _SEL + r"\s+(.+?)\s+(?:from|in|dans|de)\s+(.+?)" + _B),
    (100, "upload", r"(?:upload|attach|t[eé]l[eé]verser|joindre)\s+(.+?)\s+(?:to|in|into|dans|sur)\s+(.+?)" + _B),
    (90,  "check",   r"(?:check|tick|cocher)\s+(.+?)\s*(?:checkbox|box|option|case)" + _B),
    (90,  "uncheck", r"(?:uncheck|untick|d[eé]cocher)\s+(.+?)\s*(?:checkbox|box|option|case)?" + _B),
    (90,  "press",   r"(?:press|hit|appuyer\s+sur)\s+(?:the\s+)?(Enter|Return|Tab|Escape|Space|ArrowDown|ArrowUp|Entr[eé]e)\b"),
    (85,  "assert_url",   r"(?:url|address)\s+(?:is|=|should\s+be|contains?|equals?)\s+(\S+)"),
    (85,  "assert_title", r"title\s+(?:is|=|should\s+be|contains?|equals?)\s+(.+?)" + _B),
    (85,  "assert_state", r"(.+?)\s+(?:is|should\s+be|est)\s+(visible|hidden|not\s+visible|invisible|disabled|enabled|checked|d[eé]sactiv[eé]|activ[eé])" + _B),
    (80,  "user",   r"\b(?:username|user|email|identifiant|login)\s+(?:is\s+|=\s*|:\s*)?" + _NOTVAL + r"([^\s,]+)"),
    (80,  "pass",   r"\b(?:password|pass|pwd|mot\s+de\s+passe)\s+(?:is\s+|=\s*|:\s*)?" + _NOTVAL + r"([^\s,]+)"),
    (80,  "search", r"(?:search|rechercher|recherche)\s+(?:for\s+)?(.+?)" + _B),
    (70,  "navigate", _NAV + r"\s+(" + _URL_RE.pattern + r")"),
    (60,  "click",  _CLICK + r"\s+(?:on\s+)?(.+?)(?:\s+(?:button|link|icon|tab|bouton|lien))?" + _B),
    (50,  "assert_text", _ASSERT + r"\s+(?:that\s+)?(?:the\s+page\s+(?:contains?|shows?|displays?)\s+)?(.+?)" + _B),
    (40,  "navigate_bare", r"(" + _URL_RE.pattern + r")"),
]


def _scan(goal: str) -> list[tuple]:
    """Return ordered non-overlapping (kind, match) events (greedy by priority)."""
    events = []
    for prio, kind, pat in PATTERNS:
        for m in re.finditer(pat, goal, re.I):
            events.append((prio, m.start(), m.end(), kind, m))
    events.sort(key=lambda e: (-e[0], e[1]))
    kept: list[tuple] = []
    spans: list[tuple[int, int]] = []
    for prio, s, e, kind, m in events:
        if any(not (e <= os_ or s >= oe) for os_, oe in spans):
            continue
        kept.append((s, kind, m))
        spans.append((s, e))
    kept.sort(key=lambda k: k[0])
    return [(kind, m) for _, kind, m in kept]


def _expect_text(raw: str) -> str | None:
    raw = (raw or "").strip()
    q = re.search(r"['\"]([^'\"]{2,})['\"]", raw)
    if q:
        return q.group(1).strip()
    raw = re.sub(r"^(?:you\s+|that\s+|the\s+(?:message|text|page)\s+|le\s+message\s+|it\s+)+", "", raw, flags=re.I)
    return _clean(raw)[:80] or None


def build_steps(goal: str, facts: dict, autosubmit: bool = True) -> list[dict] | None:
    """Ordered, grounded steps from goal + real page facts. None if no action."""
    inputs = facts.get("inputs", [])
    steps: list[dict] = []
    has_action = explicit_click = filled_form = False

    def gtype(target, val, sel=None):
        # Ground against current facts; if absent (e.g. a later-page field), keep
        # the descriptive target so the executor grounds it LIVE on that page.
        nonlocal has_action, filled_form
        loc = sel or target
        if loc:
            steps.append({"action": "type", "detail": f"{loc} = {_clean(val)}"})
            has_action = filled_form = True

    prev_kind = None
    for kind, m in _scan(goal):
        if kind == "type_cont":
            if prev_kind not in ("type", "fill", "type_cont"):
                continue          # only a continuation when it directly follows a type/fill clause
        prev_kind = kind
        if kind in ("navigate", "navigate_bare"):
            steps.append({"action": "navigate", "detail": _strip_url(m.group(1))})
        elif kind in ("type", "type_cont"):
            tgt = _clean_target(m.group(2))
            gtype(tgt, m.group(1), select_selector(tgt, inputs))
        elif kind == "fill":
            tgt = _clean_target(m.group(1))
            gtype(tgt, m.group(2), select_selector(tgt, inputs))
        elif kind == "user":
            v = _clean(m.group(1))
            if v.lower() not in _STOP and not _URL_RE.match(v):
                gtype("username", v, select_selector("username", inputs))
        elif kind == "pass":
            gtype("password", m.group(1), select_selector("password", inputs))
        elif kind == "search":
            gtype("search", m.group(1), _search_selector(inputs))
        elif kind == "select":
            tgt = _clean_target(m.group(2))
            steps.append({"action": "select", "detail": f"{select_selector(tgt, inputs) or tgt} = {_clean(m.group(1))}"}); has_action = True
        elif kind == "upload":
            tgt = _clean_target(m.group(2))
            steps.append({"action": "upload", "detail": f"{select_selector(tgt, inputs) or tgt} = {_clean(m.group(1))}"}); has_action = True
        elif kind in ("check", "uncheck"):
            steps.append({"action": kind, "detail": _clean_target(m.group(1))}); has_action = True
        elif kind == "press":
            steps.append({"action": "press", "detail": m.group(1).capitalize()}); has_action = True
        elif kind == "click":
            steps.append({"action": "click", "detail": _clean_target(m.group(1))}); has_action = explicit_click = True
        elif kind == "assert_url":
            steps.append({"action": "assert_url", "detail": _clean(m.group(1))}); has_action = True
        elif kind == "assert_title":
            steps.append({"action": "assert_title", "detail": _expect_text(m.group(1))}); has_action = True
        elif kind == "assert_state":
            state = m.group(2).lower()
            act = {"visible": "assert_visible", "hidden": "assert_hidden", "not visible": "assert_hidden",
                   "invisible": "assert_hidden", "disabled": "assert_disabled", "enabled": "assert_enabled",
                   "checked": "assert_checked", "désactivé": "assert_disabled", "desactive": "assert_disabled",
                   "activé": "assert_enabled", "active": "assert_enabled"}.get(state, "assert_visible")
            steps.append({"action": act, "detail": _clean_target(m.group(1))}); has_action = True
        elif kind == "assert_text":
            exp = _expect_text(m.group(1))
            if exp:
                steps.append({"action": "assert", "detail": f"body contains '{exp}'"}); has_action = True

    # Auto-submit a filled form only when no explicit click/press was requested.
    if autosubmit and filled_form and not explicit_click and not any(s["action"] == "press" for s in steps) and facts.get("submit"):
        last_type = max((i for i, s in enumerate(steps) if s["action"] == "type"), default=len(steps) - 1)
        steps.insert(last_type + 1, {"action": "click", "detail": facts["submit"]})

    return steps if has_action else None


# --- Structured import (UnifyQA / any tool) -------------------------------------
# Maps a structured test case to Autonoma's internal step schema, with NO natural
# language parsing — so an ordered, typed test case (from UnifyQA test cases +
# environment + expected results) yields a reliable test by construction.

_ACTION_ALIASES = {
    "navigate": "navigate", "goto": "navigate", "go": "navigate", "open": "navigate", "visit": "navigate",
    "type": "type", "fill": "type", "input": "type", "enter": "type", "set": "type",
    "click": "click", "tap": "click", "press_button": "click", "submit": "click",
    "select": "select", "choose": "select", "pick": "select",
    "check": "check", "tick": "check", "uncheck": "uncheck", "untick": "uncheck",
    "upload": "upload", "attach": "upload",
    "press": "press", "key": "press",
    "assert": "assert", "assert_text": "assert", "verify": "assert", "expect": "assert",
    "contains": "assert", "assert_contains": "assert",
    "assert_url": "assert_url", "url": "assert_url",
    "assert_title": "assert_title", "title": "assert_title",
    "assert_visible": "assert_visible", "visible": "assert_visible",
    "assert_hidden": "assert_hidden", "hidden": "assert_hidden",
    "assert_enabled": "assert_enabled", "assert_disabled": "assert_disabled",
    "assert_checked": "assert_checked",
}


def _field(step: dict, *names, default=""):
    for n in names:
        if step.get(n) not in (None, ""):
            return str(step[n])
    return default


def from_structured(testcase: dict) -> tuple[list[dict], str | None]:
    """Convert a structured test case into (steps, base_url).

    Accepts a lenient shape:
      {name?, baseURL|base_url|url?, steps: [ {action, target|selector|element?,
       value|text|data?, url?} | free-text string ]}
    A step may also be a plain string (free natural-language step) -> parsed via
    parse_intent later by the caller. Targets/values are used verbatim (grounded
    live at run time); no NL guessing on structured steps.
    """
    base_url = None
    for k in ("baseURL", "base_url", "url", "environment_url", "env_url"):
        if testcase.get(k):
            base_url = _strip_url(str(testcase[k]))
            break

    steps: list[dict] = []
    if base_url:
        steps.append({"action": "navigate", "detail": base_url})

    raw_steps = testcase.get("steps") or []
    for raw in raw_steps:
        if isinstance(raw, str):
            steps.append({"action": "_freetext", "detail": raw})
            continue
        if not isinstance(raw, dict):
            continue
        act = _ACTION_ALIASES.get(str(raw.get("action", "")).strip().lower())
        target = _field(raw, "target", "selector", "element", "locator", "field")
        value = _field(raw, "value", "text", "data", "option", "expected")
        if act == "navigate":
            url = _field(raw, "url", "target", "value")
            if url:
                steps.append({"action": "navigate", "detail": _strip_url(url)})
        elif act == "type":
            if target:
                steps.append({"action": "type", "detail": f"{target} = {value}"})
        elif act in ("select", "upload"):
            if target:
                steps.append({"action": act, "detail": f"{target} = {value}"})
        elif act in ("click", "check", "uncheck"):
            if target:
                steps.append({"action": act, "detail": target})
        elif act == "press":
            steps.append({"action": "press", "detail": value or target or "Enter"})
        elif act == "assert":
            if value:
                steps.append({"action": "assert", "detail": f"body contains '{value}'"})
        elif act in ("assert_url", "assert_title"):
            steps.append({"action": act, "detail": value or target})
        elif act in ("assert_visible", "assert_hidden", "assert_enabled",
                     "assert_disabled", "assert_checked"):
            steps.append({"action": act, "detail": target or value})
        # unknown action kinds are ignored (safe)

    return steps, base_url
