"""Unit tests for deterministic intent parsing + fact-grounded selector mapping."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.generator import parse_intent, select_selector, build_steps

# a realistic the-internet /login page snapshot
FACTS = {
    "inputs": [
        {"id": "username", "name": "username", "type": "text", "label": "Username", "placeholder": ""},
        {"id": "password", "name": "password", "type": "password", "label": "Password", "placeholder": ""},
    ],
    "submit": 'button[type="submit"]',
}


def test_parse_intent_natural_language():
    i = parse_intent("Log into https://x.com/login with username tomsmith and password Secret1! "
                     "then verify the page contains 'You logged into a secure area'.")
    assert i["url"] == "https://x.com/login"
    names = {f["name"].lower(): f["value"] for f in i["fields"]}
    assert names["username"] == "tomsmith"
    assert names["password"] == "Secret1!"
    assert i["expect"] == "You logged into a secure area"


def test_parse_intent_type_in_selector():
    i = parse_intent("Go to https://x.com, type bob in #user, type pw in #pass, verify 'Welcome'")
    d = {f["name"]: f["value"] for f in i["fields"]}
    assert d["#user"] == "bob" and d["#pass"] == "pw"
    assert i["expect"] == "Welcome"


def test_select_selector_by_type_and_name():
    assert select_selector("password", FACTS["inputs"]) == "#password"
    assert select_selector("username", FACTS["inputs"]) == "#username"
    # explicit css passes through
    assert select_selector("#custom", FACTS["inputs"]) == "#custom"


def test_select_selector_userish_fallback():
    inputs = [{"id": "email_field", "name": "email", "type": "email"}]
    assert select_selector("login", inputs) == "#email_field"


def test_build_steps_login():
    steps = build_steps(
        "Log into https://x.com/login with username tomsmith and password Secret1! "
        "then verify the page contains 'You logged into a secure area'.", FACTS)
    kinds = [(s["action"], s["detail"]) for s in steps]
    assert kinds[0] == ("navigate", "https://x.com/login")
    # all fills BEFORE the click, using real stable selectors
    assert ("type", "#username = tomsmith") in kinds
    assert ("type", "#password = Secret1!") in kinds
    assert kinds.index(("click", 'button[type="submit"]')) > kinds.index(("type", "#password = Secret1!"))
    assert kinds[-1][0] == "assert" and "You logged into a secure area" in kinds[-1][1]


def test_build_steps_returns_none_without_fields():
    assert build_steps("just read the homepage of https://x.com", FACTS) is None


def test_url_trailing_punctuation_stripped():
    i = parse_intent("Go to https://x.com/login, type bob in #u, verify 'Hi'")
    assert i["url"] == "https://x.com/login"


def test_parse_clicks_and_expect_variants():
    i = parse_intent("Go to https://x.com then click the Sign up button and verify you see Welcome")
    assert "Sign up" in i["clicks"]
    assert i["expect"] and "Welcome" in i["expect"]


def test_build_steps_click_link_no_form():
    facts = {"inputs": [], "submit": None}
    steps = build_steps("Go to https://x.com, click 'Docs', check the page contains 'Guide'", facts)
    kinds = [(s["action"], s["detail"]) for s in steps]
    assert ("navigate", "https://x.com") in kinds
    assert ("click", "Docs") in kinds
    assert kinds[-1][0] == "assert" and "Guide" in kinds[-1][1]


def test_build_steps_search():
    facts = {"inputs": [{"id": "search_input", "name": "q", "type": "search"}], "submit": 'button[type="submit"]'}
    steps = build_steps("Go to https://x.com and search for playwright then verify 'Results'", facts)
    kinds = [(s["action"], s["detail"]) for s in steps]
    assert ("type", "#search_input = playwright") in kinds
    assert kinds[-1][0] == "assert"


def test_explicit_click_prevents_double_submit():
    facts = {"inputs": [{"id": "username", "type": "text"}], "submit": 'button[type="submit"]'}
    steps = build_steps("type bob in #username, click #go, verify 'Hi'", facts)
    clicks = [s for s in steps if s["action"] == "click"]
    assert len(clicks) == 1 and clicks[0]["detail"] == "#go"
