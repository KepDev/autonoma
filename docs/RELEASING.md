# Releasing `autonoma-qa` to PyPI

One-time setup (about 3 minutes, no API token needed):

1. Create a PyPI account (https://pypi.org/account/register/) and enable 2FA.
2. On PyPI go to **Your projects -> Publishing** (https://pypi.org/manage/account/publishing/) and add a
   **pending publisher**:
   - PyPI project name: `autonoma-qa`
   - Owner: `KepDev`  - Repository: `autonoma`
   - Workflow name: `release.yml`  - Environment name: `pypi`
3. In GitHub: **Settings -> Environments -> New environment** named `pypi`
   (optionally add yourself as a required reviewer for a manual approval gate).

## Each release
```bash
# 1) bump `version` in services/agent/pyproject.toml, commit
# 2) tag with the SAME number and push
git tag v0.5.0 && git push origin v0.5.0
```
The workflow checks that the tag matches the version, builds, runs `twine check`, and publishes.
Then `pip install autonoma-qa` works for everyone.

## Manual alternative (token)
```bash
cd services/agent && python -m build && twine upload dist/*     # needs a PyPI API token
```

## Notes
- Versions are immutable on PyPI: a bad release must be fixed with a new version (you can "yank" the bad one).
- Try it first on TestPyPI (https://test.pypi.org) with `twine upload --repository testpypi dist/*`.
