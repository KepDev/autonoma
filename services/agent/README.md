# autonoma-qa

Autonomous QA agent. Give it a goal (or a JSON test case); it drives a real browser, checks the result,
and reports a verdict with evidence, JS/network errors and accessibility findings.
**Works with or without an LLM.**

```bash
pip install autonoma-qa
playwright install chromium
autonoma "Go to https://example.com and verify the page contains Example Domain" --report report.html
autonoma --case login.json --fail-on medium
```

Exit code 0 = pass, 1 = fail or a finding at/above `--fail-on`. Optional LLM: set `LLM_PROVIDER`
(`none` | `auto` | `ollama` | `claude` | `openai` | `gemini`). Full platform (API, dashboard, CI action):
see the repository README. License: Apache-2.0.
