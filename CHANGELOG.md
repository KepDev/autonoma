# Changelog

## 0.5.1
- Fix: the LLM validator never produced a verdict for goals without an explicit check (lost prompt in 0.5.0).
- CI: lint, Docker builds and all test suites are green.

## 0.5.0
- First public release. Standalone `autonoma` CLI and full platform (API, worker, dashboard).
- Works with or without an LLM (`none` / `auto` / Ollama / Claude / OpenAI-compatible / Gemini).
- Passive findings: JS/console errors, failed requests, HTTP 4xx/5xx, WCAG accessibility (axe-core).
- Safety: navigation guard, run budgets, approval for risky steps, hardened production mode.
- Integrations: signed webhook, GitHub Issues, Jira; CI exit codes and a GitHub Action.
- Evidence in local disk or any S3-compatible store (presigned URLs).
