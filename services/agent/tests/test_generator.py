"""Unit tests for the deterministic ordered generator."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autonoma.generator import build_steps, select_selector

FACTS = {
    "inputs": [
        {"id": "username", "name": "username", "type": "text", "label": "Username"},
        {"id": "password", "type": "password", "label": "Password"},
        {"id": "country", "name": "country", "type": "select-one", "label": "Country"},
        {"id": "terms", "type": "checkbox", "label": "I agree"},
        {"id": "cv", "type": "file", "label": "CV"},
        {"id": "q", "name": "q", "type": "search"},
    ],
    "submit": 'button[type="submit"]',
}


def kinds(goal, facts=FACTS):
    return [(s["action"], s["detail"]) for s in (build_steps(goal, facts) or [])]


def test_login_order_and_submit():
    k = kinds("Log into https://x.com/login with username tomsmith and password Secret1! "
              "then verify the page contains 'You logged into a secure area'")
    assert ("type", "#username = tomsmith") in k
    assert ("type", "#password = Secret1!") in k  # '!' preserved
    assert k.index(("click", 'button[type="submit"]')) > k.index(("type", "#password = Secret1!"))
    assert k[-1] == ("assert", "body contains 'You logged into a secure area'")


def test_ordering_click_before_type():
    k = kinds("click Advanced, then type foo in #q, then click Search")
    assert [a for a, _ in k] == ["click", "type", "click"]
    assert k[0] == ("click", "Advanced") and k[2] == ("click", "Search")


def test_type_continuation_without_repeating_the_verb():
    k = kinds("type alice in Username and secret in Password, click Login and verify Welcome alice")
    assert k[:2] == [("type", "#username = alice"), ("type", "#password = secret")]
    assert [a for a, _ in k][2:] == ["click", "assert"]
    # comma form and French "et"
    assert kinds("type alice in Username, secret in Password")[:2] == k[:2]
    assert kinds("saisir alice dans Username et secret dans Password")[:2] == k[:2]


def test_continuation_does_not_swallow_other_clauses():
    # "verify Welcome in header" must stay an assertion, not become a typed value
    k = kinds("type alice in Username and verify Welcome in header")
    assert [a for a, _ in k].count("type") == 1 and k[-1][0] == "assert"
    # no preceding type clause -> not a continuation
    assert not any(a == "type" for a, _ in kinds("click Login and bob in Username"))


def test_well_specified_regression():
    k = kinds("Go to https://x.com/login, type tomsmith in #username, type Secret1! in #password, "
              "click button[type=submit], verify 'You logged into a secure area'")
    assert k[0] == ("navigate", "https://x.com/login")  # trailing comma stripped
    assert ("type", "#username = tomsmith") in k


def test_dropdown_select():
    assert ("select", "#country = France") in kinds("select 'France' from the country dropdown then verify 'Selected'")


def test_checkbox():
    k = kinds("check the 'I agree' checkbox and click Submit")
    assert ("check", "I agree") in k and ("click", "Submit") in k


def test_upload():
    assert ("upload", "#cv = resume.pdf") in kinds("upload resume.pdf to the CV field")


def test_typed_assertions():
    k = kinds("click Login and verify the url is /home and the title is Dashboard")
    assert ("assert_url", "/home") in k and ("assert_title", "Dashboard") in k
    assert ("assert_disabled", "#save") in kinds("verify the #save button is disabled")
    assert ("assert_visible", "login") in kinds("verify the login button is visible")
    assert ("assert_hidden", "error message") in kinds("check that the error message is hidden")


def test_french_verbs():
    k = kinds("Aller sur https://x.fr, saisir jean dans #username, cliquer Connexion, verifier 'Bienvenue'")
    assert ("navigate", "https://x.fr") in k
    assert ("type", "#username = jean") in k
    assert ("click", "Connexion") in k
    assert ("assert", "body contains 'Bienvenue'") in k


def test_select_selector_maps_real_input():
    assert select_selector("password", FACTS["inputs"]) == "#password"
    assert select_selector("#explicit", FACTS["inputs"]) == "#explicit"


def test_no_action_returns_none():
    assert build_steps("just look at the homepage", {"inputs": [], "submit": None}) is None


def test_press_key_prevents_autosubmit():
    k = kinds("type playwright in #q then press Enter")
    assert ("type", "#q = playwright") in k
    assert ("press", "Enter") in k
    assert all(a != "click" for a, _ in k)  # no auto-submit when a key is pressed


def test_from_structured_maps_actions():
    from autonoma.generator import from_structured
    steps, base = from_structured({
        "name": "Login", "baseURL": "https://x.com/login,",
        "steps": [
            {"action": "fill", "target": "#username", "value": "bob"},
            {"action": "type", "target": "password", "value": "pw!"},
            {"action": "select", "target": "#country", "value": "France"},
            {"action": "check", "target": "#terms"},
            {"action": "click", "target": "button[type=submit]"},
            {"action": "verify", "value": "Welcome"},
            {"action": "assert_url", "value": "/secure"},
        ],
    })
    assert base == "https://x.com/login"  # trailing comma stripped
    k = [(s["action"], s["detail"]) for s in steps]
    assert k[0] == ("navigate", "https://x.com/login")
    assert ("type", "#username = bob") in k
    assert ("type", "password = pw!") in k  # descriptive target kept for live grounding
    assert ("select", "#country = France") in k
    assert ("check", "#terms") in k
    assert ("assert", "body contains 'Welcome'") in k
    assert ("assert_url", "/secure") in k


def test_from_structured_freetext_step():
    from autonoma.generator import from_structured
    steps, _ = from_structured({"name": "x", "steps": ["click the Login button"]})
    assert steps == [{"action": "_freetext", "detail": "click the Login button"}]


def test_click_button_not_mistyped_as_credential():
    # Regression: "login button" must NOT be parsed as typing "button" into username.
    k = kinds("click the login button")
    assert ("click", "login") in k
    assert all(a != "type" for a, _ in k)


def test_freetext_step_no_premature_autosubmit():
    # A single field-fill step (as sent per-step by UnifyQA) must not auto-submit;
    # the explicit click/login step comes separately.
    k = kinds("type tomsmith in the username field")  # autosubmit defaults True here...
    # ...but with autosubmit disabled (how loop.py parses _freetext) there is no click:
    k2 = [(s["action"], s["detail"]) for s in (build_steps("type tomsmith in the username field", FACTS, autosubmit=False) or [])]
    assert k2 == [("type", "#username = tomsmith")]


def test_terse_credentials_still_parse():
    # The lookahead must not break terse "username X / password Y" phrasings.
    k = kinds("enter username tomsmith and password Secret1! then click Submit")
    assert ("type", "#username = tomsmith") in k
    assert ("type", "#password = Secret1!") in k
    assert ("click", "Submit") in k


def test_state_precondition_not_typed():
    # "User is logged in" is context, not a field-fill — must not type into username.
    steps = build_steps("user is logged in", FACTS) or []
    assert all(s["action"] != "type" for s in steps)
