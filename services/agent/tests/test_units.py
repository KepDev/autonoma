"""Unit tests for the pure logic that keeps the agent reliable."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.codegen import _quote_attrs, _expected_from_assert, build_project
from agent.loop import _parse_steps, _extract_url
from agent.risk import is_risky


def test_quote_attrs():
    assert _quote_attrs("button[type=submit]") == 'button[type="submit"]'
    assert _quote_attrs("input[name=q]") == 'input[name="q"]'
    assert _quote_attrs("#login") == "#login"
    assert _quote_attrs('input[name="q"]') == 'input[name="q"]'  # already quoted -> unchanged


def test_expected_from_assert():
    assert _expected_from_assert("title contains 'Example Domain'") == "Example Domain"
    assert _expected_from_assert("body contains Welcome") == "Welcome"
    assert _expected_from_assert("just words") is None


def test_extract_url():
    assert _extract_url("go to https://x.com/login now") == "https://x.com/login"
    assert _extract_url("https://a.b") == "https://a.b"


def test_parse_steps_object():
    steps = _parse_steps('{"steps": [{"action": "navigate", "detail": "https://x.com"}]}')
    assert steps == [{"action": "navigate", "detail": "https://x.com"}]


def test_parse_steps_bare_array():
    steps = _parse_steps('[{"action": "read", "detail": "d"}]')
    assert steps[0]["action"] == "read"


def test_parse_steps_embedded_in_text():
    raw = 'here is the plan: {"steps": [{"action":"click","detail":"#go"}]} thanks'
    assert _parse_steps(raw)[0]["detail"] == "#go"


def test_parse_steps_garbage():
    assert _parse_steps("not json at all") == []
    assert _parse_steps("") == []


def test_is_risky():
    assert is_risky("click", "Pay now") is True
    assert is_risky("click", "delete my account") is True
    assert is_risky("click", "Read more") is False
    assert is_risky("navigate", "https://example.com") is False


def test_build_project_login():
    steps = [
        {"action": "navigate", "detail": "https://x.com/login"},
        {"action": "type", "detail": "#username = bob"},
        {"action": "type", "detail": "#password = pw"},
        {"action": "click", "detail": 'button[type="submit"]'},
        {"action": "assert", "detail": "body contains Welcome"},
    ]
    files = build_project("login test", steps, "passed")
    spec = next(v for k, v in files.items() if k.endswith(".spec.ts"))
    assert "page.goto(data.baseURL" in spec
    assert 'page.fill("#username", data.inputs.username)' in spec
    assert 'page.click("button[type=\\"submit\\"]")' in spec or 'button[type="submit"]' in spec
    assert "toContainText" in spec
    import json
    data = json.loads(files["data/testdata.json"])
    assert data["inputs"]["username"] == "bob"
    assert data["baseURL"] == "https://x.com/login"
    assert "playwright.config.ts" in files and "package.json" in files
