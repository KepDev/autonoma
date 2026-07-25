"""Generate a maintainable Playwright test project from an executed run.

The point of Autonoma is not just to run a QA task once, but to hand a QA
engineer a real, versionable automation they can extend. After each run we emit
a small Playwright/TypeScript project (spec + config + dataset + package.json +
README) under <artifacts>/<run_id>/playwright/ that replays the agent's steps.
"""
from __future__ import annotations

import json
import os
import re

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_QUOTED = re.compile(r"['\"]([^'\"]+)['\"]")


def _slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "test").lower()).strip("-")
    return (s[:n] or "test").strip("-")


def _quote_attrs(sel: str) -> str:
    """Quote unquoted attribute values so the selector is valid, e.g.
    button[type=submit] -> button[type="submit"]."""
    return re.sub(r'\[([\w-]+)=([\w-]+)\]', r'[\1="\2"]', sel or "")


def _looks_like_selector(d: str) -> bool:
    d = (d or "").strip()
    return bool(d) and (d[0] in "#.[" or ("=" in d) or (" " not in d and any(c in d for c in "#.[]>")))


def _expected_from_assert(detail: str) -> str | None:
    m = _QUOTED.search(detail or "")
    if m:
        return m.group(1)
    # fall back to trailing words after "contains"/"contient"
    m = re.search(r"(?:contains|contient)\s+(.+)$", detail or "", re.I)
    return m.group(1).strip() if m else None


def _locator_expr(d: str) -> str:
    """Turn a resolved locator (css, or text=/label=/placeholder=/role=X) into a
    valid Playwright JS locator expression."""
    d = (d or "").strip()
    if d == "role=button":
        return "page.getByRole('button').first()"
    if d.startswith("role="):
        return "page.getByRole('textbox', { name: %s })" % json.dumps(d[5:])
    if d.startswith("text="):
        return "page.getByText(%s, { exact: false }).first()" % json.dumps(d[5:])
    if d.startswith("label="):
        return "page.getByLabel(%s)" % json.dumps(d[6:])
    if d.startswith("placeholder="):
        return "page.getByPlaceholder(%s)" % json.dumps(d[12:])
    if _looks_like_selector(d):
        return "page.locator(%s)" % json.dumps(_quote_attrs(d))
    return "page.getByText(%s, { exact: false }).first()" % json.dumps(d)


def build_project(goal: str, steps: list[dict], verdict: str | None) -> dict[str, str]:
    """Return {relative_path: file_contents} for the generated project."""
    base_url = ""
    inputs: dict[str, str] = {}
    expected: list[str] = []
    body_lines: list[str] = []
    has_assert = False

    for s in steps:
        action = s.get("action", "")
        detail = s.get("detail", "") or ""
        if action == "navigate":
            m = _URL_RE.search(detail)
            url = m.group(0) if m else detail.strip()
            if not base_url:
                base_url = url
                body_lines.append("  await page.goto(data.baseURL, { waitUntil: 'domcontentloaded' });")
            else:
                body_lines.append("  await page.goto('%s', { waitUntil: 'domcontentloaded' });" % url)
        elif action == "click":
            body_lines.append("  await %s.click();" % _locator_expr(detail))
        elif action == "type":
            if " = " in detail:
                sel, text = detail.rsplit(" = ", 1)
            else:
                sel, _, text = detail.partition("=")
            sel, text = sel.strip(), text.strip()
            field = sel.split("=", 1)[1] if sel.startswith(("label=", "placeholder=", "role=")) else sel
            base = _slug(field, 24).replace("-", "_") or "value"
            key, n = base, 2
            while key in inputs:
                key, n = f"{base}_{n}", n + 1
            inputs[key] = text
            body_lines.append("  await %s.fill(data.inputs.%s);" % (_locator_expr(sel), key))
        elif action == "assert":
            exp = _expected_from_assert(detail)
            cls = re.match(r"class\s*=\s*(\S+)", detail.strip())
            if exp:
                expected.append(exp)
                has_assert = True
                if "title" in detail.lower():
                    body_lines.append("  await expect(page).toHaveTitle(new RegExp(%s, 'i'));" % json.dumps(re.escape(exp)))
                else:
                    body_lines.append("  await expect(page.locator('body')).toContainText(%s);" % json.dumps(exp))
            elif cls:
                has_assert = True
                raw = cls.group(1)
                sel = raw if any(c in raw for c in ".#[ ") else "." + raw  # compound selector vs bare class
                body_lines.append("  await expect(page.locator(%s).first()).toBeVisible();" % json.dumps(sel))
            elif _looks_like_selector(detail):
                has_assert = True
                body_lines.append("  await expect(page.locator(%s).first()).toBeVisible();" % json.dumps(detail.strip()))
            else:
                body_lines.append("  // assert: %s (no explicit expectation extracted)" % detail)
        else:  # read / other -> observation checkpoint
            body_lines.append("  // observe: %s" % (detail or "inspect page"))

    if not has_assert:
        goal_exp = _expected_from_assert(goal)
        if goal_exp:
            expected.append(goal_exp)
            body_lines.append("  // fallback assertion derived from the goal")
            body_lines.append("  await expect(page.locator('body')).toContainText(%s);" % json.dumps(goal_exp))

    base_url = base_url or "https://example.com"
    title = goal.replace("\n", " ").strip()[:120] or "generated test"
    slug = _slug(title)

    spec = (
        "import { test, expect } from '@playwright/test';\n"
        "import data from '../data/testdata.json';\n\n"
        "// Auto-generated by Autonoma from a natural-language run.\n"
        "// Verdict at generation time: %s\n\n"
        "test(%s, async ({ page }) => {\n"
        "%s\n"
        "});\n"
    ) % ((verdict or "n/a").replace("\n", " "), json.dumps(title), "\n".join(body_lines))

    config = (
        "import { defineConfig, devices } from '@playwright/test';\n\n"
        "export default defineConfig({\n"
        "  testDir: './tests',\n"
        "  fullyParallel: true,\n"
        "  reporter: [['html', { open: 'never' }], ['list']],\n"
        "  use: {\n"
        "    baseURL: %s,\n"
        "    trace: 'on-first-retry',\n"
        "    screenshot: 'only-on-failure',\n"
        "    video: 'retain-on-failure',\n"
        "  },\n"
        "  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],\n"
        "});\n"
    ) % json.dumps(base_url)

    dataset = json.dumps({"baseURL": base_url, "inputs": inputs, "expected": expected}, indent=2, ensure_ascii=False)

    pkg = json.dumps({
        "name": "autonoma-" + slug,
        "version": "1.0.0",
        "private": True,
        "scripts": {"test": "playwright test", "report": "playwright show-report"},
        "devDependencies": {"@playwright/test": "1.49.1"},
    }, indent=2)

    readme = (
        "# " + title + "\n\n"
        "Test Playwright **généré automatiquement par Autonoma** à partir d'un run en\n"
        "langage naturel. Édite `tests/*.spec.ts` et `data/testdata.json` pour l'étendre.\n\n"
        "## Installation & exécution\n\n"
        "```bash\n"
        "npm install\n"
        "npx playwright install chromium\n"
        "npm test              # lance les tests\n"
        "npm run report        # ouvre le rapport HTML\n"
        "```\n\n"
        "## Structure\n\n"
        "- `tests/` — les specs (cas de test).\n"
        "- `data/testdata.json` — jeu de données (URL, inputs, valeurs attendues).\n"
        "- `playwright.config.ts` — configuration (baseURL, trace, vidéo, reporter).\n\n"
        "> Prompt d'origine : " + title + "\n"
    )

    return {
        "tests/" + slug + ".spec.ts": spec,
        "playwright.config.ts": config,
        "data/testdata.json": dataset,
        "package.json": pkg,
        "README.md": readme,
    }


def write_project(out_dir: str, goal: str, steps: list[dict], verdict: str | None) -> list[str]:
    files = build_project(goal, steps, verdict)
    written = []
    for rel, content in files.items():
        path = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(rel)
    return written
