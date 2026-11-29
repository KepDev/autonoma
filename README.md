# Autonoma

> Agent IA autonome qui reçoit une instruction en langage naturel, planifie, observe un
> environnement informatique, agit (clic / clavier / navigateur / fichiers), vérifie le
> résultat et produit un **rapport + preuves**.

**Positionnement** : *Autonomous QA Engineer*, **100 % open source (Apache-2.0)** — exécute des
parcours et du testing exploratoire sur des applications web, trouve les bugs, génère des preuves
(vidéo, captures, logs), avec CI, webhooks, GitHub Issues (et Jira en option).

## Fonctionne avec ou sans LLM

![Autonoma demo: a real run on the bundled demo app](docs/demo.gif)

*A real run, no LLM: the login passes, and Autonoma still flags 404s, a console error and WCAG violations.
Try it yourself: `python examples/demo.py` (regenerate the GIF with `examples/make_demo_gif.py`).*
| Mode | Ce que ça donne | Coût |
|---|---|---|
| **Sans LLM** (`LLM_PROVIDER=none`) | Objectifs déterministes : URL + champs à saisir + vérifications explicites (« vérifie que la page contient X »), cas de test structurés, détection passive de bugs (erreurs JS/console/réseau/HTTP) | 0 — aucun compte, aucune clé |
| **Auto** (`auto`, défaut) | Utilise Ollama local s'il tourne, sinon bascule sans LLM | 0 |
| **LLM local** (`ollama`) | Objectifs en langage libre, auto-réparation de sélecteurs | 0 (votre machine) |
| **LLM cloud** (`claude`/`openai`/`gemini`) | Idem, modèles plus puissants | à l'usage |

Aucune dépendance à Azure ni à un service payant. Un LLM injoignable est détecté une seule fois
puis ignoré : le run continue en mode déterministe.

## État
- [x] Étape 1 — Analyse marché & positionnement → `docs/01-market-and-positioning.md`
- [x] Étape 1 — Architecture initiale → `docs/02-initial-architecture.md`
- [x] **Phase 1 — Scaffolding du repo** (ce commit) → `docs/03-phase1-scaffold.md`
- [x] Phase 2 — grounding, evidence (video/screenshots, local disk or any S3-compatible store: MinIO/R2/S3 via `S3_*`, served through presigned URLs), auth + rate limiting, live WebSocket, dashboard, reports
- [x] Phase 3 — production hardening, passive bug detection, navigation guard, OpenAI/Gemini providers, run budgets, CI CLI/Action, webhook + GitHub Issues/Jira, LLM-optional mode
- [ ] Next — visual diff, finer RBAC, vision fallback for non-DOM apps

## Structure
```
autonoma/
  apps/web/           # Next.js — créer un run + suivre le statut (placeholder)
  services/api/       # FastAPI — runs API, modèles, enqueue Redis
  services/agent/     # worker: Planner→Executor→Validator + Playwright
  infra/              # docker-compose (postgres, redis, api, agent)
  packages/shared/    # (à venir) types partagés
  docs/               # 01 marché · 02 archi · 03 phase 1
```

## Démarrage rapide

### Option 1 — Standalone (aucun Docker, aucun serveur, aucun LLM)
```bash
pip install ./services/agent && playwright install chromium     # or, once published: pip install autonoma-qa
autonoma "Go to https://example.com and verify the page contains Example Domain" --report report.html
autonoma --case my-test.json --fail-on medium                   # structured test case (JSON)
```
(From a source checkout you can also run `cd services/agent && python -m autonoma.cli ...`.)
Exit code 0 = pass, 1 = fail / finding ≥ `--fail-on`. Artifacts (video, screenshots) go to a temp folder (`--out`).
Example case: `{"name":"login","url":"https://app/login","steps":[{"action":"type","target":"#user","value":"alice"},{"action":"click","target":"Login"},{"action":"assert","value":"Welcome"}]}`

### Option 2 — Plateforme complète (API + dashboard + historique)
```bash
cp .env.example .env          # ajuste OLLAMA_BASE_URL / provider si besoin
make up                       # build + up: postgres, redis, api, agent
# dans un autre terminal :
make seed-run                 # crée un run de test
# ou l'UI :
cd apps/web && npm install && npm run dev   # http://localhost:3000
```
API : http://localhost:8000/health · http://localhost:8000/runs

## Use in CI
```bash
AUTONOMA_URL=https://autonoma.example.com AUTONOMA_TOKEN=... \
  python packages/cli/autonoma_cli.py run "Go to https://staging.app and verify login works" \
  --report report.html --fail-on high
```
Exit codes: 0 pass · 1 failed / finding ≥ `--fail-on` · 2 usage error · 3 timeout. A ready-made
GitHub Action lives in `packages/github-action`. Per-run budgets: `RUN_TIMEOUT_SECONDS`, `MAX_LLM_CALLS_PER_RUN`.

## Production
```bash
cp .env.example .env     # set APP_ENV=production, JWT_SECRET (>=32 chars), CORS_ORIGINS, DB password
docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --build
```
In production mode the API refuses to boot with the default `JWT_SECRET` or `CORS_ORIGINS=*`.
Probes: `/health` (liveness), `/health/ready` (DB + Redis, 503 if degraded). Images run as non-root,
Postgres/Redis are not exposed on the host. Put a TLS reverse proxy (Caddy/nginx) in front and set
`TRUST_PROXY_HEADERS=true`.

## Tests & CI
Agent, API and CLI suites (`pytest`), including a real-Chromium end-to-end run with no LLM. CI GitHub Actions (`.github/workflows/ci.yml`) sur push/PR — pour un repo PRIVE, active la facturation Actions (gratuit jusqu'a 2000 min/mois). Alternative 100% gratuite et locale : `make hooks` installe un hook pre-push qui lance les tests avant chaque push (aucune minute GitHub).
```bash
cd services/agent && pytest tests -q
cd services/api && pytest tests -q
```

## Stack
Next.js · FastAPI (Python) · PostgreSQL · Redis · **Playwright** (Computer Use) · Docker.
AI layer **optionnelle** et multi-provider : none / auto / Ollama / Claude / OpenAI (and compatible) / Gemini, with retry + backoff.
Every run also reports passive findings: JS exceptions, console errors, failed requests, HTTP 4xx/5xx,
and WCAG accessibility violations (axe-core, offline; medium/low severity so they don't fail CI by default).
Navigation is guarded (http/https only, cloud-metadata blocked, optional `ALLOWED_DOMAINS`).
When a run finishes, Autonoma can POST a signed webhook (Slack/Teams/any) and open GitHub issues (or Jira bugs)
for serious findings — see the Integrations block in `.env.example`.

## Licence
Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE). Contributions welcome:
[CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md).

## Méthode
Construction **étape par étape** : chaque étape est expliquée, livrée, testable, puis
validée avant la suivante.
