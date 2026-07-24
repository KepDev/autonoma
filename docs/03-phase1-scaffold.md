# Autonoma — Phase 1 · Scaffolding (livré)

## Ce qui a été construit
Un squelette **runnable de bout en bout** (le chemin critique fonctionne) :

1. **infra/docker-compose.yml** — postgres + redis + api + agent, un `make up`.
2. **services/api** (FastAPI) :
   - `POST /runs` crée un run, le persiste, et le pousse sur une file Redis.
   - `GET /runs`, `GET /runs/{id}` (avec ses steps), `GET /health`.
   - Modèles : `organizations, users, projects, runs, run_steps` (create_all au boot).
3. **services/agent** (worker) :
   - Consomme la file Redis, exécute la **boucle agent** et réécrit le résultat en base.
   - `providers/` : abstraction LLM multi-provider (Ollama implémenté ; Claude/GPT/Gemini à brancher).
   - `loop.py` : **Planner → Executor → Validator** (plan JSON via LLM, exécution via navigateur, verdict via LLM).
   - `tools/browser.py` : **Playwright** (navigate/click/type/read/screenshot), grounding DOM-first.
4. **apps/web** (Next.js) : UI minimale — saisir une instruction, lancer, suivre le statut/verdict.

## Comment tester
```bash
cp .env.example .env
make up
make seed-run     # -> renvoie un run "queued", l'agent le passe running -> passed/failed
curl http://localhost:8000/runs        # voir le statut + verdict
```
> Le worker télécharge Chromium au build (`playwright install`). Par défaut le provider est
> Ollama : renseigne `OLLAMA_BASE_URL` (ton Ollama local ou le tunnel Cloudflare).

## Limites assumées (traitées en Phase 2)
- Pas encore d'auth/RBAC réelle (endpoints ouverts en local).
- Grounding basique (sélecteurs bruts du plan LLM) — Phase 2 : accessibilité + vision secours + retries.
- Preuves non encore stockées sur R2 (vidéo/captures) ni streamées en live (WebSocket).
- `create_all` au lieu de migrations Alembic.

## Prochaine étape proposée (Phase 2, à valider)
Brancher le provider **Claude**, ajouter le **grounding accessibilité + retries**, stocker la
**vidéo/preuves** et exposer un **WebSocket** pour la timeline live + replay dans le dashboard.
