# Contributing to Autonoma

Thanks for helping! Autonoma is Apache-2.0 and must keep working **with and without an LLM**.

## Setup
```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r services/api/requirements.txt -r services/api/requirements-dev.txt \
            -r services/agent/requirements.txt -r services/agent/requirements-dev.txt
playwright install chromium                          # needed for the end-to-end test
make hooks                                           # run tests before every push (free CI)
```

## Run the tests
```bash
cd services/api   && python -m pytest tests -q
cd services/agent && python -m pytest tests -q       # includes a real-Chromium e2e, no LLM needed
cd packages/cli   && python -m pytest -q
```

## Ground rules
- **No required paid service.** Every feature must have a path that works with `LLM_PROVIDER=none`;
  LLM-only features must degrade gracefully (see `agent/loop.py` fallbacks).
- **Add a test** for behaviour you add or fix. Prefer small, focused cases.
- **Integrations are best-effort**: they must never change a run's outcome.
- **Security-sensitive code** (navigation guard, auth) needs a negative test.
- Keep PRs focused; describe the *why*. Python style: type hints, short docstrings where non-obvious.

## Good first areas
Visual diff, finer RBAC, more providers, dashboard polish, docs/translations.
Security issues: do **not** open a public issue, see [SECURITY.md](SECURITY.md).
